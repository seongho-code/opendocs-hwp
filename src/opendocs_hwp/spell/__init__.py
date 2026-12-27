"""맞춤법 검사 of Korean text, on this computer only: the words and the rules behind the editor's underlines.

A word (어절) is accepted when it can be read as known words and their endings (noun + 조사, verb or adjective stem +
어미, compounds, the helping verbs written together); it is wrong when it matches a rule of ``rules.py`` (됬다, 몇일,
왠지 ...) or cannot be read at all. 띄어쓰기 is not checked. Only 한글 is checked: a word that touches 영문, digits or
한자 is left to the rules.

The word data (``words.xz``) is made by ``tools/make_spell_data.py`` from mecab-ko-dic (Apache-2.0, see
``LICENSE.txt``); it is read at the first use. Standard library only, no network.

    from opendocs_hwp import spell
    spell.check('몇일 동안 않되었다.')   # [Issue(0, 2, '몇일', 'rule', '며칠', ...), ...]
    spell.suggest('맞춤뻡')             # ['맞춤법', ...]
"""

from __future__ import annotations

import lzma
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import rules

__all__ = ["Issue", "check", "correct", "suggest", "check_request", "MAX_WORD"]

DATA = Path(__file__).with_name("words.xz")
MAX_WORD = 40  # a longer run of 한글 is not read (and never flagged)
SUGGESTIONS = 8
NEAR_MAX = 20  # a longer word gets only the correction of a rule or a split in two
# what one request of the editor may hold (check_request)
MAX_TEXTS, MAX_TEXT, MAX_TOTAL, MAX_WORDS = 2000, 50_000, 200_000, 5000

_HANGUL_RUN = re.compile("[가-힣]+")
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JONG = ["", *"ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"]
# the vowels (jung) by number
A, AE, YA, YAE, EO, E, YEO, YE, O, WA, WAE, OE, YO, U, WEO, WE, WI, YU, EU, YI, I = range(21)
N, L, M, B, SS, H, G, D, S = (_JONG.index(c) for c in "ㄴㄹㅁㅂㅆㅎㄱㄷㅅ")
LM = _JONG.index("ㄻ")


def _split(s: str) -> tuple[int, int, int]:
    code = ord(s) - 0xAC00
    return code // 588, code % 588 // 28, code % 28


def _join(cho: int, jung: int, jong: int) -> str:
    return chr(0xAC00 + cho * 588 + jung * 28 + jong)


def _with(word: str, jong: int) -> str:
    cho, jung, _ = _split(word[-1])
    return word[:-1] + _join(cho, jung, jong)


def _jong(word: str) -> int:
    return (ord(word[-1]) - 0xAC00) % 28


# -- conjugation: the forms of a stem that endings attach to ----------------------------------------------------------
# '0' the stem before a consonant ending, 'r' the ㄹ stem without its ㄹ (아는), '1' before an ending that takes 으,
# 'N' 'L' 'M' 'B' with that final (간 갈 감 갑), '2' the 아/어 form (먹어), 'S' the form before 세요.

def _aeo(stem: str) -> list[str]:
    """The 아/어 forms of a stem (먹 → 먹어, 오 → 와 오아, 모르 → 몰라)."""
    cho, jung, jong = _split(stem[-1])
    head = stem[:-1]
    bright = jung in (A, O, YA)
    out: list[str] = []
    if stem.endswith("하"):
        return [head + "해", head + "하여", head + "하"]  # 하지만 → 생각지
    if jong:
        out.append(stem + ("아" if bright else "어"))
        if jong == B:
            out.append(head + _join(cho, jung, 0) + "워")
            if stem[-1] in "돕곱":
                out.append(head + _join(cho, jung, 0) + "와")
        elif jong == D:
            out.append(_with(stem, L) + ("아" if bright else "어"))
        elif jong == S:
            out.append(_with(stem, 0) + ("아" if bright else "어"))
        elif jong == H:
            changed = {A: AE, EO: E, YA: YAE, YEO: YE}.get(jung)
            if changed is not None:
                out.append(head + _join(cho, changed, 0))
                if jung == EO:
                    out.append(head + _join(cho, AE, 0))
        return out
    if jung in (A, EO):
        out.append(stem)
    elif jung in (AE, E, YEO, YE):
        out += [stem, stem + "어"]
    elif jung == O:
        out += [head + _join(cho, WA, 0), stem + "아"]
    elif jung == U:
        out += [head + _join(cho, WEO, 0), stem + "어"]
        if stem[-1] == "푸":
            out.append(head + "퍼")
    elif jung == EU:
        if stem[-1] == "르" and head:
            prev = _split(head[-1])
            vowel = A if prev[1] in (A, O, YA) else EO
            if not prev[2]:
                out.append(head[:-1] + _join(prev[0], prev[1], L) + _join(5, vowel, 0))
            out.append(stem + "러")
        vowel = A if head and _split(head[-1])[1] in (A, O, YA) else EO
        out.append(head + _join(cho, vowel, 0))
    elif jung == I:
        out += [head + _join(cho, YEO, 0), stem + "어"]
    elif jung == OE:
        out += [head + _join(cho, WAE, 0), stem + "어"]
    else:
        out.append(stem + "어")
    return out


def _eu(stem: str) -> list[str]:
    """The forms before 으-endings (먹으, 가, 도우, 들으, 파라)."""
    cho, jung, jong = _split(stem[-1])
    if not jong or jong == L:
        return [stem]
    out = [stem + "으"]
    if jong == B:
        out.append(stem[:-1] + _join(cho, jung, 0) + "우")
    elif jong == D:
        out.append(_with(stem, L) + "으")
    elif jong == S:
        out.append(_with(stem, 0) + "으")
    elif jong == H:
        out.append(_with(stem, 0))
    return out


# the kinds as bits
F0, FR, F1, FN, FL, FM, FB, F2, FS = (1 << i for i in range(9))
_KINDS = {"0": F0, "r": FR, "1": F1, "N": FN, "L": FL, "M": FM, "B": FB, "2": F2, "S": FS}


def _finals(base: str, add) -> None:
    jong = _jong(base)
    if not jong:
        add(_with(base, N), FN)
        add(_with(base, L), FL)
        add(_with(base, M), FM)
        add(_with(base, B), FB)
    elif jong == L:
        add(_with(base, N), FN)
        add(base, FL)
        add(_with(base, LM), FM)
        add(_with(base, B), FB)


def _forms(stem: str, out: dict[str, int]) -> None:
    """The first-level forms of a stem. 시, 었 and 겠 after them are read by ``_Table.kinds``."""
    def add(form: str, kind: int) -> None:
        out[form] = out.get(form, 0) | kind

    add(stem, F0)
    if _jong(stem) == L:
        add(_with(stem, 0), FR)
    for base in _eu(stem):
        add(base, F1)
        _finals(base, add)
    for form in _aeo(stem):
        add(form, F2)


class _Table:
    """The forms of a set of stems, with what grows on them: 시 (하시, 먹으시), the past (갔, 먹었, 갔었) and 겠."""

    def __init__(self, stems) -> None:
        self.base: dict[str, int] = {}
        for stem in stems:
            _forms(stem, self.base)

    def kinds(self, form: str, depth: int = 0) -> int:
        out = self.base.get(form, 0)
        if depth > 3 or not form:
            return out
        last, head = form[-1], form[:-1]
        if not "가" <= last <= "힣":
            return out
        jong = _jong(form)
        # the past: a 아/어 form with ㅆ (갔 ← 가, 먹었 ← 먹어), and 었 once more
        if jong == SS and last != "겠":
            if self.kinds(_with(form, 0), depth + 1) & F2 or (last in "었" and self._past(head, depth)):
                return out | F0
        if last == "으" and head and (self._past(head, depth) or head[-1] == "겠" and self.kinds(head, depth + 1) & F0):
            out |= F1
        if last == "어" and head and (self._past(head, depth) or head[-1] == "겠" and self.kinds(head, depth + 1) & F0):
            out |= F2
        if last == "겠" and head and (self.kinds(head, depth + 1) & F0):
            out |= F0
        # 시: after the form that takes 으 (만드시 from 만들)
        si = {"시": F0 | F1, "셔": F2, "세": FS, "신": FN, "실": FL, "심": FM, "십": FB}.get(last)
        if si and head:
            base = self.base.get(head, 0) & F1 and _jong(head) != L
            if base or self.base.get(head, 0) & FR:
                out |= si
        if last == "어" and head.endswith("시") and self.kinds(head, depth + 1) & F0:
            out |= F2
        return out

    def _past(self, form: str, depth: int) -> bool:
        return bool(form) and "가" <= form[-1] <= "힣" and _jong(form) == SS and form[-1] != "겠" and \
            bool(self.kinds(form, depth + 1) & F0)


# -- the data ---------------------------------------------------------------------------------------------------------

# endings that take 으 after a final (먹으면, not 먹면)
_EU_ONLY = ("면", "며", "므", "려", "러")
# endings that only keep old or regional speech, which would hide typos
_NO_ENDING = re.compile("께|껄|꺼|읍|ㅂ늰|ㅂ딘|니아|^따|^삽|^사오|^사옵|^엇|^앗|^엿다|입쇼|깝쇼|라우$|당께|잉$|늬|뎌|쟈|져|졔|띠|싀|듸|뎬|댄$|니께|디다|디더|거이|닝|긔|믜")
_PREFIXES = frozenset("불 군 기 제 신 구 총 부 재 각 대 비 미 무 전 본 당 주 타 양 동 소 고 저 신 최 초 준 반 왕 귀 폐 별 매 연 총 범 탈 친 반 항 내 외".split())
_SUFFIXES = frozenset(
    "죄 례 폭 적 성 화 률 율 비 용 등 제 별 장 자 원 소 실 과 팀 청 부 국 처 권 상 하 내 외 중 후 전 간 측 분 액 금 료 기 관 사 법 령 안 서 표 품 물 "
    "량 수 들 님 씨 쯤 씩 여 당 형 식 풍 계 군 층 점 선 력 도 시 구 읍 면 리 동 로 길 호 년 월 일 개 명 회 차 번 째 인 급 증 론 학 감 값 "
    "집 책 판 망 업 세 채 직 진 장 지 처 청 체 총 편 함 행 형 호 회 율 력 력 발 산 생 문 설 성 색 심 감 판 터 단 대 말 초 상 가 단 업 조 면 "
    "죄 례 건 치 통 편 지 조 항 호 관 란 록 력 로 류 배 순 열 역 연 염 용 원 위 율 은 음 의 이 임 작 재 쪽 쌍 끼 여".split()) - {"의", "은", "이", "을", "를", "는"}
_NOMINAL_STEMS = ("하", "되", "시키", "당하", "받", "드리", "없", "있", "같", "스럽", "답", "롭", "치", "거리", "대", "나", "지", "내")
_HELPERS = ("하", "주", "보", "내", "버리", "놓", "두", "있", "가", "오", "드리", "지", "나", "대", "빠지", "치우", "먹", "쌓", "말", "드시")
# words the source misses that official documents use
_EXTRA_NOUNS = frozenset([f"{c}목" for c in "가나다라마바사아자차카타파하"] + "과오납 누리집 붙임 별첨 별표 별지 서식 갑질 챗봇 메타버스 키오스크 와이파이 텀블러 셀프 웹툰 앱 블로그 유튜브 드론".split())
_EXTRA_PREDS = ("이", "아니")
# 이다 after a vowel without its 이 (저다, 저예요)
_EXTRA_JOSA = frozenset("엔 에선 에겐 께선 론 으론 로선 으로선 까진 부턴 에서부턴 만으론 뿐만 이란 이라".split())
# written together with the noun after them; 띄어쓰기 is not checked
_DETERMINERS = frozenset("여러 모든 온갖 두 세 네 한 첫 새 온 각 이 그 저 맨 몇 매 양 현 총 약".split())
_NUMERALS = frozenset("일이삼사오육칠팔구십백천만억조몇수여한두세네")
_UNITS = frozenset("원 명 건 개 번 회 차 년 월 일 시 분 초 곳 쪽 장 대 호 층 배 만 억 조".split())
_AFTER_ONE = frozenset("별 적 용 죄 료 비 장 측 씨".split())  # also after a noun of one syllable
# the last syllable of an ending that a 조사 may follow (가고는, 살기에, 하는지를)
_BEFORE_JOSA = frozenset("기고서게지다라냐자까가데바며록러려어아여움음함임됨")
_SURNAMES = frozenset("김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류나진지엄채원천방공현함변염여추도소석선설마길연위표명기반라왕금옥육인맹제모탁국어은편용")
# a syllable that may have been left out
_LEFT_OUT = "하합해이의을를은는다"
_VOWEL_COPULA = frozenset("다 며 고 면 지만 라 라는 란 라고 라며 라서 냐 니 죠 지 야 요 예요 에요".split())


@dataclass(frozen=True)
class _Data:
    nouns: frozenset[str]
    names: frozenset[str]
    adverbs: frozenset[str]
    josa: frozenset[str]
    forms: _Table
    helpers: _Table
    suffixed: _Table
    endings: dict[int, frozenset[str]]  # kind -> the tails that can follow a form of that kind


_lock = threading.Lock()


def _endings(source: list[str]) -> dict[int, frozenset[str]]:
    words = set(source)
    out: dict[str, set[str]] = {k: set() for k in "01rNLMB2S"}
    jamo = {"ㄴ": "N", "ㄹ": "L", "ㅁ": "M", "ㅂ": "B"}
    for e in words:
        if not e or _NO_ENDING.search(e):
            continue
        first = e[0]
        if first in jamo:
            out[jamo[first]].add(e[1:])
        elif first < "가":
            continue
        elif first == "으":
            out["1"].add(e[1:])
        elif first in "아어여":
            if len(e) > 1 or first != "여":
                out["2"].add(e[1:])
        elif first in "었았였":
            continue  # the past is a form of the stem
        else:
            eu = "으" + e in words
            if first in _EU_ONLY or (eu and first == "려"):
                out["1"].add(e)
            else:
                out["0"].add(e)
                if eu or first in "니시세오":
                    out["1"].add(e)
                if first in "는네니노냐" or first in "시세신실십셨오":
                    out["r"].add(e)
    out["2"] |= {"", "서", "서요", "도", "야", "야지", "야만", "요", "라", "라도", "야죠", "야겠", "다", "다가", "지", "지요", "죠",
                 "써", "서는", "서도", "야만", "라고", "주", "내"}
    out["0"] |= {"기", "지", "고", "게", "다", "든", "던", "자", "죠", "네", "는", "는데", "습니다", "습니까", "듯", "듯이", "도록"}
    out["1"] |= {"", "면", "며", "면서", "니", "므로", "려", "려고", "려면", "러", "나", "로", "오", "니까", "리라", "리"} - {""}
    out["N"] |= {"", "다", "데", "지", "가", "바", "다면", "다는", "다고"}
    out["L"] |= {"", "까", "게", "수록", "지", "때", "뿐", "만큼", "래", "래요", "라", "것"} - {"때", "것"}
    out["M"] = {""}  # 함, 먹음: only 조사 follow
    out["B"] |= {"니다", "니까", "시다", "시오"}
    out["S"] = {"요"}
    return {_KINDS[k]: frozenset(v) for k, v in out.items()}


@lru_cache(maxsize=1)
def _load() -> _Data:
    groups: dict[str, list[str]] = {}
    current: list[str] = []
    for line in lzma.decompress(DATA.read_bytes()).decode("utf-8").split("\n"):
        if line.startswith("@"):
            current = groups.setdefault(line[1:], [])
        elif line:
            current.append(line)
    # 돼, 해 and the like are forms, not stems
    forms = _Table({w for w in (*groups["preds"], *_EXTRA_PREDS) if w[-1] != "돼"})
    helpers = _Table(_HELPERS)
    suffixed = _Table((*_NOMINAL_STEMS, "이"))
    return _Data(frozenset(groups["nouns"]) | _EXTRA_NOUNS, frozenset(groups["names"]), frozenset(groups["adverbs"]),
                 (frozenset(groups["josa"]) | _EXTRA_JOSA) - {"ㄹ"}, forms, helpers, suffixed, _endings(groups["endings"]))


def _data() -> _Data:
    with _lock:  # one server thread builds it, the others wait
        return _load()


# -- reading a word ---------------------------------------------------------------------------------------------------

def _agrees(noun: str, josa: str) -> bool:
    """은/는, 이/가, 을/를, 과/와, 으로/로 after the noun's last sound."""
    final = _jong(noun)
    first = josa[0]
    if first in "은을과" and not final:
        return False
    if first in "는를와" and final:
        return False
    if josa == "가" and final:
        return False
    if josa.startswith("으로") and (not final or final == L):
        return False
    if josa.startswith("로") and final and final != L:
        return False
    if josa == "아" and not final:
        return False
    if final and josa.startswith(("며", "면", "라")):  # 이 falls away only after a vowel
        return False
    return not (josa == "야" and final)


def _chains(before: str, after: str) -> bool:
    """Can the 조사 ``after`` follow one ending in ``before``: 에서는, 만을, not 서을 or 람를."""
    if after[0] in "은는을를이가" and after[:2] not in ("이나", "이라", "이란", "이며", "이든", "이랑", "이야"):
        final = _jong(before)
        return bool(final) == (after[0] in "은을이")
    return True


class _Reader:
    def __init__(self, data: _Data, words: frozenset[str] = frozenset()) -> None:
        self.d = data
        self.words = words  # the user's own words: nouns
        self.cache: dict[str, bool] = {}
        self.noun_cache: dict[str, bool] = {}

    def josa(self, tail: str, depth: int = 0) -> bool:
        """``tail`` is a chain of 조사."""
        if tail in self.d.josa:
            return True
        if depth >= 3:
            return False
        return any(tail[:i] in self.d.josa and _chains(tail[i - 1], tail[i:]) and self.josa(tail[i:], depth + 1)
                   for i in range(len(tail) - 1, 0, -1))

    def noun(self, word: str) -> bool:
        """A noun, or nouns and affixes written together."""
        hit = self.noun_cache.get(word)
        if hit is None:
            hit = self.noun_cache[word] = self._noun(word)
        return hit

    def _noun(self, word: str) -> bool:
        nouns = self.d.nouns
        if word in nouns or word in self.words or len(word) == 2 and word[0] in nouns and word[1] in _AFTER_ONE:  # 팀별
            return True
        n = len(word)
        best = [99] * (n + 1)  # the fewest parts up to here
        best[0] = 0
        short = [False] * (n + 1)  # that way ends in an affix: not two in a row
        for i in range(n):
            if best[i] > 5:
                continue
            for j in range(i + 1, n + 1):
                part = word[i:j]
                if len(part) >= 2:
                    ok = part in nouns or part in self.words
                else:
                    ok = (not short[i] and part in _SUFFIXES and i > 1) or (i == 0 and part in _PREFIXES and n > 2)
                if ok and best[i] + 1 < best[j]:
                    best[j] = best[i] + 1
                    short[j] = len(part) == 1
        return best[n] <= 5

    def predicate(self, word: str, table: _Table, depth: int = 0) -> bool:
        endings = self.d.endings
        for i in range(len(word), 0, -1):
            kinds = table.kinds(word[:i])
            if not kinds:
                continue
            tail = word[i:]
            for kind in (F0, FR, F1, FN, FL, FM, FB, F2, FS):
                if not kinds & kind:
                    continue
                tails = endings[kind]
                if tail in tails or (not tail and kind & (F2 | FN | FL | FM)):
                    return True
                # an ending with 조사 after it: 고는, 기에, 음을
                for j in range(len(tail) - 1, -1, -1):
                    stop = tail[j - 1] if j else word[i - 1]
                    if (tail[:j] in tails and stop in _BEFORE_JOSA if j else kind == FM) and self.josa(tail[j:]) and \
                            _chains(stop, tail[j:]):
                        return True
                if kind == F0 and tail.startswith(("기", "음")) and (len(tail) == 1 or self.josa(tail[1:])):
                    return True
            if kinds & F2 and tail and depth < 2 and self.predicate(tail, self.d.helpers, depth + 1):
                return True  # 해주다, 되어있다
        return False

    def copula(self, head: str, rest: str) -> bool:
        """``rest`` is 이다 after the noun ``head`` (이 falls away after a vowel: 저다, 저였다)."""
        if rest.startswith(("이", "인", "일", "임", "입", "였")) and self.predicate(rest, self.d.suffixed):
            return True
        if _jong(head):
            return False
        if rest.startswith(("였", "여")):
            return self.predicate("이" + ("었" + rest[1:] if rest[0] == "였" else "어" + rest[1:]), self.d.suffixed)
        return rest in _VOWEL_COPULA or (rest[0] not in "은을음으어아었" and self.predicate("이" + rest, self.d.suffixed))

    def word(self, word: str) -> bool:
        hit = self.cache.get(word)
        if hit is None:
            hit = self.cache[word] = self._word(word)
        return hit

    def _word(self, word: str) -> bool:
        d = self.d
        if len(word) <= 1:
            return True
        if word in d.adverbs or word in d.names or word in d.josa or self.predicate(word, d.forms):
            return True
        # 담당자은: a whole noun with the wrong one of 은/는, 을/를 is not a compound with a place name
        wrong = len(word) > 2 and word[-1] in "은을" and not _jong(word[:-1]) and word not in d.nouns and \
            word[:-1] in d.nouns
        if not wrong and self.noun(word):
            return True
        if word[0] in _NUMERALS and all(c in _NUMERALS or c in _UNITS for c in word):
            return True  # 억원, 백명
        n = len(word)
        for i in range(n - 1, 0, -1):
            head, rest = word[:i], word[i:]
            noun = self.noun(head) or head in d.names
            adverb = head in d.adverbs
            if (noun or adverb) and self.josa(rest) and _agrees(head, rest):
                return True
            # a noun of one syllable takes only few of these: 힘없다, 돈 받다
            if noun and (self.copula(head, rest) or (len(head) > 1 or rest.startswith(("없", "있", "같", "받"))) and self.predicate(rest, d.suffixed)):
                return True
            if (noun or adverb) and rest in ("히", "이", "게", "들이", "치", "껏"):
                return True
            if head in _DETERMINERS and (len(rest) > 1 and self.word(rest) or rest in _UNITS or rest == "줄"):
                return True
            if noun and len(head) > 1 and rest in ("케", "치", "토록", "씨", "모"):
                return True  # 불안케, 흔치
            if i == 3 and word[0] in _SURNAMES and rest[0] == "씨" and (len(rest) == 1 or self.josa(rest[1:])):
                return True
            if i == 1 and word[0] in _SURNAMES and rest[0] in "씨모" and (len(rest) == 1 or self.josa(rest[1:])):
                return True  # 김씨, 문모
            if rest.startswith("들") and noun and len(rest) > 1 and (self.josa(rest[1:]) or self.copula("들", rest[1:])):
                return True
        return False


@lru_cache(maxsize=2)
def _new_reader(words: frozenset[str]) -> _Reader:
    return _Reader(_data(), words)


def _reader(words: frozenset[str] = frozenset()) -> _Reader:
    reader = _new_reader(words)
    if len(reader.cache) > 100_000:  # a long session over many documents
        reader.cache.clear()
        reader.noun_cache.clear()
    return reader


# -- checking ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Issue:
    start: int  # offsets in the text, in code points
    end: int
    word: str
    kind: str  # 'rule' (a known mistake, with its correction) or 'word' (not a known word)
    fix: str | None = None
    note: str | None = None


def _touching(c: str) -> bool:
    """A neighbour that makes a run of 한글 part of something else: 영문, digits, 한자, 자모, ○."""
    return (c.isascii() and c.isalnum()) or "一" <= c <= "鿿" or "㄰" <= c <= "㆏" or c in "○□△◇●■◯%~㎡㎥㎞㎏㎝㎜"


def _kept(text: str, a: int, b: int, words: frozenset[str]) -> bool:
    """Is [a, b) inside an occurrence of one of the user's words?"""
    return any(text.find(w, max(0, b - len(w)), min(len(text), a + len(w))) >= 0 for w in words)


def _rule_issues(text: str, words: frozenset[str]) -> list[Issue]:
    """The rules' matches as whole words: 됬다 is marked and replaced as 됐다, not 됬 alone."""
    groups: list[list] = []  # [start, end, matches]
    for a, b, fix, note in rules.matches(text):
        if _kept(text, a, b, words):
            continue
        if groups and b <= groups[-1][1]:  # another one in the same run: the run is not walked again
            groups[-1][2].append((a, b, fix, note))
            continue
        start, end = a, b
        while start and "가" <= text[start - 1] <= "힣":
            start -= 1
        while end < len(text) and "가" <= text[end] <= "힣":
            end += 1
        if groups and start < groups[-1][1]:
            groups[-1][1] = max(groups[-1][1], end)
            groups[-1][2].append((a, b, fix, note))
        else:
            groups.append([start, end, [(a, b, fix, note)]])
    out = []
    for start, end, found in groups:
        fixed, at = [], start
        for a, b, fix, _ in found:
            fixed += [text[at:a], fix]
            at = b
        out.append(Issue(start, end, text[start:end], "rule", "".join([*fixed, text[at:end]]), found[0][3]))
    return out


def check(text: str, words: frozenset[str] = frozenset()) -> list[Issue]:
    """The mistakes of ``text``, in order and not overlapping. ``words``: the user's own words."""
    issues = _rule_issues(text, words)
    reader = None
    ruled = list(issues)  # in order and apart
    k = 0
    closing = "」』”’\")]>》〉'"
    for m in _HANGUL_RUN.finditer(text):
        a, b = m.span()
        if b - a < 2 or b - a > MAX_WORD:
            continue
        before, after = text[a - 1:a], text[b:b + 1]
        if (before and (_touching(before) or before in closing)) or (after and _touching(after)):
            continue
        while k < len(ruled) and ruled[k].end <= a:
            k += 1
        if k < len(ruled) and ruled[k].start < b:
            continue
        reader = reader or _reader(words)
        if before == "\u0001" and reader.josa(m.group()):
            continue  # a 조사 after a footnote mark or another control
        if not reader.word(m.group()):
            issues.append(Issue(a, b, m.group(), "word"))
    issues.sort(key=lambda i: i.start)
    return issues


def correct(word: str) -> bool:
    """Is ``word`` (a run of 한글) accepted?"""
    return not check(word)


# -- suggestions ------------------------------------------------------------------------------------------------------

_NEAR_CHO = ({0, 1, 15}, {3, 4, 16}, {7, 8, 17}, {9, 10}, {12, 13, 14}, {2, 5}, {11, 18})
_NEAR_JUNG = ({AE, E}, {OE, WAE, WE}, {YE, E, YAE}, {O, U, EO}, {EU, U}, {EU, I, YI, WI}, {A, EO}, {O, YO}, {U, YU})
_NEAR_JONG = ({0, N}, {N, _JONG.index("ㄶ")}, {S, SS, D, _JONG.index("ㅈ"), _JONG.index("ㅊ"), _JONG.index("ㅌ"), H},
              {G, _JONG.index("ㄲ"), _JONG.index("ㅋ")}, {B, _JONG.index("ㅍ"), _JONG.index("ㅄ")}, {L, _JONG.index("ㄺ"), LM})


def _near(groups, a: int, b: int) -> bool:
    return any(a in g and b in g for g in groups)


# 조사 written in the form of the other kind of last sound: 책를, 학교을
_ALLOMORPHS = (("을", "를"), ("은", "는"), ("이", "가"), ("과", "와"), ("으로", "로"), ("이나", "나"), ("이랑", "랑"))


def _candidates(word: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for pair in _ALLOMORPHS:
        for a, b in (pair, pair[::-1]):
            if len(word) > len(a) and word.endswith(a):
                out[word[: -len(a)] + b] = 0.3

    def add(text: str, cost: float) -> None:
        if text != word and cost < out.get(text, 99):
            out[text] = cost

    for i in range(1, len(word) + 1):
        for extra in _LEFT_OUT:
            add(word[:i] + extra + word[i:], 2.5)
    for i, c in enumerate(word):
        cho, jung, jong = _split(c)
        head, tail = word[:i], word[i + 1:]
        for k in range(19):
            if k != cho:
                add(head + _join(k, jung, jong) + tail, 1.0 if _near(_NEAR_CHO, cho, k) else 2.6)
        for k in range(21):
            if k != jung:
                add(head + _join(cho, k, jong) + tail, 0.8 if _near(_NEAR_JUNG, jung, k) else 2.4)
        for k in range(28):
            if k != jong:
                add(head + _join(cho, jung, k) + tail, 0.9 if _near(_NEAR_JONG, jong, k) else 1.8 if not k or not jong else 2.4)
        if len(word) > 2:
            add(head + tail, 1.5 if i and word[i - 1] == c else 2.2)
        if i + 1 < len(word):
            add(head + word[i + 1] + c + word[i + 2:], 1.6)
        # a sound carried over to the next syllable: 마춤 → 맞춤, 먹어 written 머거
        if i + 1 < len(word):
            ncho, njung, njong = _split(word[i + 1])
            if jong and ncho == 11 and jong in (1, 4, 7, 8, 16, 17, 19, 21, 22):
                carried = _CHO.index(_JONG[jong])
                add(head + _join(cho, jung, 0) + _join(carried, njung, njong) + word[i + 2:], 1.7)
    return out


def suggest(word: str, limit: int = SUGGESTIONS, words: frozenset[str] = frozenset()) -> list[str]:
    """What ``word`` may have meant: the rule's correction, else near words and a split in two."""
    if not word or len(word) > MAX_WORD or not _HANGUL_RUN.fullmatch(word):
        return []
    fixed, end = "", 0
    for a, b, fix, _ in rules.matches(word):
        fixed += word[end:a] + fix
        end = b
    if end:
        return [fixed + word[end:]]
    reader = _reader(words)
    scored = sorted((cost, text) for text, cost in _candidates(word).items()) if len(word) <= NEAR_MAX else []
    found: list[tuple[float, int, str]] = []
    for cost, text in scored:
        if len(found) >= limit * 3 and cost > found[-1][0]:
            break
        if reader.word(text) and not any(rules.matches(text)):
            # a word of the dictionary before a compound or a conjugated reading
            exact = 0 if text in reader.d.nouns or text in reader.d.adverbs else 1
            found.append((cost, exact, text))
    for i in range(1, len(word)):
        left, right = word[:i], word[i:]
        if reader.word(left) and reader.word(right) and not any(rules.matches(f"{left} {right}")):
            short = len(left) == 1 or len(right) == 1
            if short and not (right[0] in "수것줄바지때데" or left in "그이저한두세몇새헌온안못잘더"):
                continue
            found.append((1.4 if short else 1.75, 1, f"{left} {right}"))
    found.sort()
    return [text for _, _, text in found[:limit]]


# -- the editor's request ---------------------------------------------------------------------------------------------

def _wire(text: str, issues: list[Issue]) -> list[list]:
    """``[start, end, note, fix]`` with the offsets in UTF-16 units."""
    out, seen, extra = [], 0, 0
    for i in issues:
        extra += sum(1 for c in text[seen:i.start] if c > "\uffff")
        seen = i.start
        out.append([i.start + extra, i.end + extra, i.note, i.fix])  # (a marked run is 한글: one unit each)
    return out


def check_request(body: dict) -> dict:
    """What ``POST /api/spell`` answers: ``{"texts": [..]}`` → ``{"issues": [[[start, end, note, fix], ..], ..]}`` with
    the offsets in UTF-16 units (``note`` and ``fix`` are null for an unknown word), ``{"suggest": word}`` →
    ``{"suggestions": [..]}``; both may carry the user's own ``words``. ``ValueError`` for anything else or too
    much."""
    own = body.get("words", [])
    if not isinstance(own, list) or len(own) > MAX_WORDS or \
            not all(isinstance(w, str) and len(w) <= MAX_WORD for w in own):
        raise ValueError("bad words")
    words = frozenset(w for w in own if _HANGUL_RUN.fullmatch(w))
    if "suggest" in body:
        word = body["suggest"]
        if not isinstance(word, str) or len(word) > 2 * MAX_WORD:
            raise ValueError("bad word")
        return {"suggestions": suggest(word, words=words)}
    texts = body.get("texts")
    if not isinstance(texts, list) or len(texts) > MAX_TEXTS or \
            not all(isinstance(t, str) and len(t) <= MAX_TEXT for t in texts) or sum(map(len, texts)) > MAX_TOTAL:
        raise ValueError("bad texts")
    return {"issues": [_wire(t, check(t, words)) for t in texts]}
