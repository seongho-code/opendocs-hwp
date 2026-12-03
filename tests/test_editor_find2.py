"""찾기/바꾸기 3차: the matching engine (js/findlib.js) and the pure parts of 문단 정렬 / 블록 계산 (js/blocklib.js), run
with node (tests/find_check.mjs)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

node = shutil.which("node")


@pytest.fixture(scope="module")
def checks():
    if node is None:
        pytest.skip("node is not installed")
    run = subprocess.run([node, str(Path(__file__).with_name("find_check.mjs"))], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_plain_case_and_whole_word(checks):
    assert checks["basic"] == {"plain": ["문단", "문단"], "none": [], "empty": []}
    assert checks["case"] == {"off": ["Word", "word", "WORD"], "on": ["word"]}
    w = checks["whole"]
    # a particle (조사) sticks to the word: 학교에서 does not contain the whole word 학교 [추정]
    assert w["particle"] == ["학교", "학교", "학교"] and w["loose"] == ["학교", "학교"]
    assert w["latin"] == ["cat", "cat", "cat"]  # not concat, not cat_1
    assert w["digit"] == ["12", "12"]
    assert w["punctQuery"] == ["(cat)", "(cat)"]  # an edge that is not a word character needs no boundary


def test_ignore_space_choseong_and_multi(checks):
    n = checks["nospace"]
    assert n["text"] == ["한글문서", "한글  문서", "한글 문서"] and n["off"] == ["한글 문서"]
    assert n["queryNoSpace"] == ["한글 문서"] and n["caseAndSpace"] == ["AB", "a  b"]
    c = checks["choseong"]
    assert c["basic"] == ["가나", "그네", "고니"]
    assert c["mixed"] == ["가나"]  # a syllable and an initial together
    assert c["off"] == ["ㄱㄴ"]  # without the option the jamo is just a character
    assert c["double"] == ["까", "꼬"] and c["edge"] == ["힣", "하", "ㅎ", "흐"]
    assert c["word"] == ["학교", "한글"]
    m = checks["multi"]
    assert m["any"] == ["사과", "배", "포도"] and m["longer"] == ["사과나무"]
    assert m["off"] == ["사과,배"] and m["emptyItems"] == [] and m["order"] == [[0, 1], [1, 2]]


def test_wildcards_and_regex(checks):
    w = checks["wild"]
    assert w["q"] == ["가나다"] and w["star"] == ["가나다", "가나나다"]
    assert w["literal"] == ["a?b"] and w["literalStar"] == ["a*b"]
    assert w["noCross"] == [[4, 6]]  # a control (U+FFFC) is not matched by ? or *
    assert w["groups"] == "yy/x"  # wildcards are groups: $1 = ?, $2 = *
    r = checks["regex"]
    assert r["digits"] == ["12", "345"] and r["group"] == ["34-12", "[12-34]", "$1", "|"]
    assert r["caseI"] == ["abc"] and r["caseS"] == ["ABC"] and r["whole"] == ["cat", "dog"]
    assert r["zeroLen"] == [] and r["unicode"] == ["한글"] and r["textIsLiteral"] == ["("]
    assert r["controlBlocks"] == [[4, 7]]  # `.` does not run over a control
    assert all(err and n == 0 for err, n in r["bad"])  # a bad regex is a message, never an exception
    assert r["badMessage"].startswith("정규식이 올바르지 않습니다")
    assert checks["replaceText"] == "$1"  # in plain mode the replacement is literal


def test_format_conditions(checks):
    f = checks["format"]
    assert f["bold"] == ["s0#0:0-6:굵은 글씨 ", "s0#1:0-9:굵은 보통 이어서", "T:0#0:0-7:칸 안의 글씨"]
    assert f["boldText"] == ["s0#0:3-5:글씨", "T:0#0:5-7:글씨"] and f["boldTextNone"] == ["s0#1:3-5:보통"]
    assert f["notBold"] == ["s0#0:9-11:글씨", "s0#0:16-18:글씨"]
    for k in ("italicUnder", "color", "face", "latinFace", "size"):
        assert f[k] == ["s0#0:12-18:기울임 글씨"], k
    assert f["shadeAny"] == f["shadeColor"] == ["s0#1:5-9: 이어서"]
    assert f["shadeNone"] == ["s0#0:3-5:글씨", "T:0#0:5-7:글씨"]
    assert f["spanning"] == []  # a match over two shapes must meet the condition in both
    assert f["align"] == f["paraOnly"] == f["runsJoin"] == ["s0#1:0-9:굵은 보통 이어서"]
    assert f["paraText"] == ["s0#1:6-9:이어서"] and f["paraTextOther"] == []
    assert f["tableCell"] == ["T:0#0:0-1:칸"] and f["none"] == []
    assert f["error"].startswith("정규식이") and f["condition"] == [False, True, True, False]
    assert f["changes"] == {"bold": True, "underline": "NONE", "color": "#FF0000", "faces": ["X"] * 7, "size": 1250, "shade": None}


def test_scope_and_controls(checks):
    s = checks["scope"]
    assert s["all"] == ["s0#0", "s0#0", "s0#0", "T"] and s["lists"] == ["T:0"] and s["secondSection"] == ["s1#0:0-5:둘째 구역"]
    c = checks["controls"]
    assert c["table"] == ["s0#2:4-5"] and c["bookmark"] == ["s1#0:5-6"] and c["pagebreak"] == ["s0#3:0-1"]
    assert c["section"] == ["s1#0:0-1"] and c["picture"] == [] and c["note"] == []
    assert {"table", "picture", "shape", "equation", "footnote", "endnote", "field", "bookmark", "hyperlink", "memo", "pagebreak",
            "columnbreak", "section"} <= set(checks["controlKinds"])
    assert checks["place"] == ["본문", "표"]


def test_paragraph_sort_order(checks):
    s = checks["sort"]
    assert s["korean"] == ["가방", "가위", "나비", "다람쥐", "라면", "마차"]
    assert s["desc"] == ["다람쥐", "나비", "가방"]
    mixed = s["mixed"]
    assert mixed.index("가") < mixed.index("나") < mixed.index("다") and mixed.index("a") < mixed.index("b") and mixed[0] == "1"
    assert s["numericOff"] == ["file1", "file10", "file2"] and s["numericOn"] == ["file1", "file2", "file10"]
    assert s["field"] == ["y\t1\tb", "z\t2\tc", "x\t3\ta"]
    assert s["fieldNumeric"] == ["y,9", "x,10", "z,100"] and s["fieldSpace"] == ["b  가", "a  나", "c  다"]
    assert s["missingField"] == ["c,가", "a,나", "b"] and s["missingFieldDesc"] == ["a,나", "c,가", "b"]  # empty keys go last
    assert s["stable"] == [0, 1, 2] and s["already"] == [0, 1, 2]


def test_block_calc(checks):
    c = checks["calc"]
    assert c["simple"] == [3, 6, 2, 1, 3, False]
    assert c["commas"] == [2, 6912.5, 3456.25, 1234, 5678.5, True]
    assert c["negative"][:2] == [3, -4] and c["negative"][3:5] == [-5, 3]
    assert c["paren"][:2] == [2, -500]
    assert c["dates"][:2] == [3, 2027]  # 2024-01-02 is 2024, 1 and 2, no minus signs
    assert c["none"] == [0, 0, 0, 0, 0, False] and c["decimals"][1] == 0.3 and c["leadingDot"][1] == 0.75
    assert c["inWords"][0] == 0  # digits stuck to a letter are not numbers
    assert c["fmt"] == ["1,234,567.5", "1234567.5", "0.3", "-1,234", "100", "0"]
