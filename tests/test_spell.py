"""맞춤법 (``opendocs_hwp.spell``): the known mistakes and their corrections, ordinary writing that must not be marked,
suggestions, the user's words, the server's ``/api/spell`` with odd and oversized requests, and that the licence of the
word data goes where the data goes."""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from opendocs_hwp import spell

from test_editor_e2e import server  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent

# ordinary writing: nothing here may be marked
GOOD = [
    "대한민국은 민주공화국이다. 모든 국민은 법 앞에 평등하다.",
    "신청서를 제출하여 주시기 바랍니다. 담당자에게 문의하시면 됩니다.",
    "먹었습니다. 갔었다. 도와주세요. 들었던 지어진 추워서 몰라서 써야 하얀 파란 그래서 아름다운",
    "해야 할 것으로 보인다. 그렇게 되어 있어 돼서 됐습니다. 있었겠지만 하였으며 되므로",
    "참석해 주시기 바랍니다. 협조 부탁드립니다. 검토하겠습니다. 추진할 계획입니다. 개최하오니 알려드리니",
    "학생들은 선생님께서 말씀하셨다. 저는 학교에 갑니다. 사업계획서 예산집행지침 정보통신기술 시행령",
    "서울특별시 부산광역시 종로구 세종대로. 안녕하세요, 감사합니다. 수고하셨습니다. 괜찮아요.",
    "사과였다. 책이었다. 학교다. 학교예요. 책이에요. 가지고 있는 것처럼 뿐만 아니라",
    "회의실 예약은 누리집에서 신청하면 되며, 사용 후에는 반드시 정리 정돈을 해 주세요.",
    "어제 비가 많이 내려서 길이 미끄러웠는데, 다행히 아무도 다치지 않았어요. 점심은 뭐 먹을까요?",
    "2024년도의 3개월간 10만원을 PC를 통해 「개인정보 보호법」에 따라 (이하 \"법\"이라 한다) 漢字를",
    "\u0001\u0001첫 문단의 각주\u0001는 그대로",
    # right words that look like the mistakes of rules.py
    "주민들께 알려 드립니다. 학생들께서는 아드님들께 전해 주세요. 가을께 마을께",
    "불을 꺼야 합니다. 전원을 꺼 주세요. 제작년도를 확인하세요. 몇 일자리가 늘었나",
    "돼지고기 되도록 되게 마련이다. 사슴 햇살 햇빛 엇갈린 타깃",
]

# (as written, what it is replaced with)
RULED = [
    ("됬습니다", "됐습니다"), ("않되는", "안 되는"), ("안되요", "안 돼요"), ("몇일", "며칠"), ("몇 일", "며칠"), ("어의없는", "어이없는"),
    ("웬지", "왠지"), ("왠일인지", "웬일인지"), ("금새", "금세"), ("희안한", "희한한"), ("설겆이를", "설거지를"), ("되야", "돼야"),
    ("할께", "할게"), ("일일히", "일일이"), ("오랫만에", "오랜만에"), ("어떻해", "어떡해"), ("역활을", "역할을"), ("뵈요", "봬요"),
    ("했읍니다", "했습니다"), ("있슴", "있음"), ("돼는", "되는"), ("만듬", "만듦"), ("알겟습니다", "알겠습니다"),
]

# (as written, a suggestion that must be offered)
UNKNOWN = [
    ("책를", "책을"), ("학교을", "학교를"), ("정부은", "정부는"), ("맞춤뻡", "맞춤법"), ("대한민굿", "대한민국"), ("게획", "계획"),
    ("서류룰", "서류를"), ("제춯", "제출"),
]


@pytest.mark.parametrize("text", GOOD)
def test_ordinary_writing_is_not_marked(text):
    assert spell.check(text) == []


@pytest.mark.parametrize("wrong,right", RULED)
def test_known_mistakes(wrong, right):
    found = spell.check(f"그래서 {wrong} 했다")
    assert [(i.word, i.kind, i.fix) for i in found] == [(wrong, "rule", right)]
    assert found[0].note and spell.check(right) == []


@pytest.mark.parametrize("wrong,right", UNKNOWN)
def test_unknown_words_and_suggestions(wrong, right):
    assert [(i.word, i.kind) for i in spell.check(wrong)] == [(wrong, "word")]
    assert right in spell.suggest(wrong)


def test_offsets_and_two_mistakes_in_one_word():
    text = "가 몇일 뒤 됬됬다"
    found = spell.check(text)
    assert [(text[i.start:i.end], i.fix) for i in found] == [("몇일", "며칠"), ("됬됬다", "됐됐다")]


def test_the_users_words_are_nouns():
    word = "쀍뛟"
    assert spell.check(f"{word}에서는") != [] and spell.check(f"{word}에서는 {word}이다", frozenset({word})) == []
    assert spell.check("금새 마을", frozenset({"금새"})) == []


def test_request():
    got = spell.check_request({"texts": ["😀 몇일", "", "abc"], "words": ["", "abc"]})
    assert got["issues"][0] == [[3, 5, "'며칠'로 적습니다", "며칠"]]  # (UTF-16: the emoji takes two)
    assert got["issues"][1:] == [[], []]
    assert "책을" in spell.check_request({"suggest": "책를"})["suggestions"]
    for bad in ({}, {"texts": "가"}, {"texts": [1]}, {"texts": [None]}, {"texts": ["가"], "words": "가"},
                {"texts": ["가"], "words": ["가" * 41]}, {"texts": ["가"], "words": ["가"] * 5001},
                {"texts": ["가"] * 2001}, {"texts": ["가" * 50001]}, {"texts": ["가" * 50000] * 5},
                {"suggest": 3}, {"suggest": "가" * 81}):
        with pytest.raises(ValueError):
            spell.check_request(bad)


def test_odd_text_is_quick_and_does_not_fail():
    spell.check("준비")
    rng = random.Random(16)
    pool = ["가", "됬", "되", "요", " ", " ", "안", "않", "몇", "일", "을", "를", "은", "하", "다", "ㄱ", "a", "1", "\u0001", "漢",
            "\ud800", "😀", "'", "\n", "뷁", "읭", "ᄒ"]
    started = time.monotonic()
    for _ in range(300):
        text = "".join(rng.choice(pool) for _ in range(rng.randrange(80)))
        last = 0
        for i in spell.check(text):
            assert last <= i.start < i.end <= len(text)
            last = i.end
        spell.suggest("".join(rng.choice(pool) for _ in range(rng.randrange(1, 6))))
    for text in ("됬" * 50000, "되요 " * 16000, "가" * 50000, " ".join("가나다라마바사아자차" * 4 for _ in range(1000))):
        spell.check(text[:50000])
    assert spell.suggest("가" * 41) == [] and spell.suggest("abc") == []
    assert time.monotonic() - started < 60  # (a few seconds; quadratic work would take minutes)


def _post(server, body: bytes, token: bool = True):  # noqa: F811
    base, _, key = server.url.partition("?t=")
    headers = {"Content-Type": "application/json"} | ({"X-OpenDocs-Token": key} if token else {})
    req = urllib.request.Request(base + "api/spell", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.loads(res.read())


def test_server(server):  # noqa: F811
    assert _post(server, json.dumps({"texts": ["몇일"]}).encode())["issues"][0][0][3] == "며칠"
    assert _post(server, b'{"texts": ["\\ud800 \\uac00\\ub098"]}')["issues"]
    for body, status in ((b"not json", 400), (b"[]", 400), (b"{}", 400), (b'{"texts": [[[]]]}', 400),
                         (b"[" * 100000, 400), (json.dumps({"texts": ["가" * 60000]}).encode(), 400)):
        with pytest.raises(urllib.error.HTTPError) as refused:
            _post(server, body)
        assert refused.value.code == status
    with pytest.raises(urllib.error.HTTPError) as refused:
        _post(server, b'{"texts": []}', token=False)
    assert refused.value.code == 403


def test_size_and_notice():
    assert spell.DATA.stat().st_size < 1_200_000
    assert "Apache License" in spell.DATA.with_name("LICENSE.txt").read_text(encoding="utf-8")
    for path in (ROOT / "NOTICE", spell.DATA.with_name("LICENSE.txt")):
        assert "mecab-ko-dic" in path.read_text(encoding="utf-8")
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"opendocs_hwp.spell" = ["*.xz", "*.txt"]' in project and "spell/LICENSE.txt" in project


@pytest.mark.parametrize("wrong, right", [
    ("않됩니다", "안 됩니다"), ("않된다", "안 된다"), ("않 됐다", "안 됐다"), ("김치찌게를", "김치찌개를"), ("부숴진", "부서진"),
    ("모자르다", "모자라다"), ("어떻하지", "어떡하지"), ("인삿말", "인사말"), ("건들이지", "건드리지"), ("넉넉치 않다", "넉넉지 않다"),
    ("바꼈다", "바뀌었다"), ("헛점이", "허점이"), ("절대절명의", "절체절명의"), ("홍보컨텐츠", "홍보콘텐츠"), ("메세지를", "메시지를"),
    ("워크샵에서", "워크숍에서"), ("컨셉이", "콘셉트가"), ("컨셉", "콘셉트"), ("케익을", "케이크를"), ("로보트가", "로봇이"), ("콜센타", "콜센터"),
])
def test_wrong_spellings_the_word_data_holds(wrong, right):
    """mecab-ko-dic was made to read real text, so it lists common misspellings too: the rules come first."""
    text, shift = wrong, 0
    for issue in spell.check(wrong):
        assert issue.kind == "rule"
        text = text[:issue.start + shift] + issue.fix + text[issue.end + shift:]
        shift += len(issue.fix) - (issue.end - issue.start)
    assert text == right


@pytest.mark.parametrize("text", ["부숴서 버렸다", "벽을 부숴 버렸다", "생각지 못한 일", "루마니아", "콘센트", "찌개", "김치 케이크와 로봇",
                                  "수수료의 일부로 쓴다", "규정에 상치되는", "실증이 필요하다", "안쪽과 바깥", "모자랐다", "가던지 물었다"])
def test_right_words_near_the_spelling_rules(text):
    assert spell.check(text) == []
