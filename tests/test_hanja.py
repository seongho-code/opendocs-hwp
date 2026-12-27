"""한글 ↔ 한자: the data, 두음 법칙 and the readings (``opendocs_hwp.hanja``), the same rules in the browser's
``hanjalib.js`` (node), the server's ``/api/hanja`` and that the notice of the data goes where the data goes."""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from opendocs_hwp import hanja
from test_editor_e2e import server  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

# (한자, how it is written in 한글)
READINGS = [
    ("女子", "여자"), ("理由", "이유"), ("男女", "남녀"), ("老人", "노인"), ("來日", "내일"), ("年度", "연도"),  # 두음 법칙
    ("羅列", "나열"), ("行列", "행렬"), ("比率", "비율"), ("確率", "확률"), ("百分率", "백분율"), ("分裂", "분열"),  # 렬·률
    ("新女性", "신여성"), ("男尊女卑", "남존여비"), ("合理化", "합리화"),  # inside compounds
    ("音樂", "음악"), ("娛樂", "오락"), ("樂園", "낙원"), ("樂山", "요산"), ("金融", "금융"), ("金氏", "김씨"),  # several readings
    ("不動産", "부동산"), ("不當", "부당"), ("不可", "불가"), ("自動車", "자동차"), ("自轉車", "자전거"),
    ("敗北", "패배"), ("北京", "북경"), ("茶", "차"), ("李", "이"), ("大韓民國憲法", "대한민국헌법"),
]


@pytest.mark.parametrize("chars,hangul", READINGS)
def test_reading(chars, hangul):
    assert hanja.to_hangul(chars) == hangul


def test_other_text_stays():
    assert hanja.to_hangul("學校에 가다 (abc 123) 🌲") == "학교에 가다 (abc 123) 🌲"
    assert hanja.to_hangul("") == ""
    # the second code points of characters with several readings (KS X 1001 has them as compatibility ideographs)
    assert hanja.to_hangul("李樂") == "이악"


def test_initial_sound_law():
    pairs = {"녀": "여", "뇨": "요", "뉴": "유", "니": "이", "랴": "야", "려": "여", "례": "예", "료": "요", "류": "유",
             "리": "이", "라": "나", "래": "내", "로": "노", "뢰": "뇌", "루": "누", "르": "느", "남": "남", "가": "가"}
    assert {k: hanja.initial(k) for k in pairs} == pairs
    assert hanja.initial("a") == "a"


def test_candidates_and_meanings():
    assert hanja.candidates("한자")[0] == "漢字"
    assert hanja.candidates("여자")[0] == "女子"
    assert hanja.candidates("이유")[0] == "理由"
    assert "學校" in hanja.candidates("학교") and "大韓民國" in hanja.candidates("대한민국")
    assert hanja.candidates("한")[:2] == ["韓", "漢"]
    assert "女" in hanja.candidates("여") and "女" in hanja.candidates("녀")
    assert hanja.candidates("뷁뷁") == [] and hanja.candidates("a") == []
    assert hanja.meaning("漢", "한") == "한수 한"
    assert "성 금" in hanja.meaning("金", "금")


def test_every_candidate_can_be_written_by_an_old_font():
    """The words hold KS X 1001 한자 only, which every Korean font has."""
    data = hanja._data()
    for words in data.words.values():
        for w in words:
            w.encode("cp949")


def test_size_and_notice():
    assert hanja.DATA.stat().st_size < 1_000_000
    for path in (ROOT / "NOTICE", hanja.DATA.with_name("LICENSE.txt")):
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "Choe Hwanjin" in text and "Redistributions in binary form must reproduce" in text
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"opendocs_hwp.hanja" = ["*.xz", "*.txt"]' in project and "hanja/LICENSE.txt" in project


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_browser_rules_match(tmp_path):
    data = tmp_path / "hanja.txt"
    data.write_bytes(hanja.text_data())
    words = sorted(hanja._data().readings)
    texts = [c for c, _ in READINGS] + words[::97] + ["".join(words[i:i + 3]) for i in range(0, len(words), 2003)]
    texts += ["學校에 가다 李樂 🌲 不知道 一列 出列 規律 法率"]
    keys = ["한자", "여자", "학교", "대한민국", "한", "녀", "없는낱말"]
    runs = ["학교에", "우리학교", "대한민국", "가", "뷁", "학교에서공부"]
    out = subprocess.run([NODE, str(ROOT / "tests" / "hanja_check.mjs")], check=True, capture_output=True,
                         input=json.dumps({"path": str(data), "texts": texts, "words": keys, "runs": runs}), text=True, timeout=120)
    got = json.loads(out.stdout)
    assert got["hangul"] == [hanja.to_hangul(t) for t in texts]
    assert got["candidates"] == [hanja.candidates(k) for k in keys]
    before = [r[w["from"]:w["from"] + w["length"]] if w else None for r, w in zip(runs, got["before"])]
    assert before == ["학교", "학교", "대한민국", "가", None, "공부"]
    assert [runs[5][w["from"]:w["from"] + w["length"]] for w in got["inside"][5]][0] == "학교"


def test_server_gives_the_data_with_the_token_only(server):  # noqa: F811
    base, _, token = server.url.partition("?t=")
    req = urllib.request.Request(base + "api/hanja", headers={"X-OpenDocs-Token": token})
    with urllib.request.urlopen(req, timeout=30) as res:
        assert res.read() == hanja.text_data()
        assert res.headers["Content-Type"].startswith("text/plain")
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(base + "api/hanja", timeout=30)
    assert refused.value.code == 403
