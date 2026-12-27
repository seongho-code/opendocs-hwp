"""한글 ↔ 한자: readings of 한자 and the word list behind the editor's 한자 바꾸기.

The data (``hanja.xz``) is made by ``tools/make_hanja_data.py`` from libhangul's hanja dictionary (BSD 3-clause,
see ``LICENSE.txt`` next to it). The browser has the same rules in ``app/static/js/hanjalib.js``.

    from opendocs_hwp import hanja
    hanja.to_hangul('女子와 男女의 理由')      # '여자와 남녀의 이유'
    hanja.candidates('한자')                  # ['漢字', '漢子', '韓子']
"""

from __future__ import annotations

import lzma
import unicodedata
from functools import lru_cache
from pathlib import Path

__all__ = ["to_hangul", "candidates", "meaning"]

DATA = Path(__file__).with_name("hanja.xz")
WORD_MAX = 4

_NIEUN, _RIEUL, _IEUNG, _DIGEUT, _JIEUT = 2, 5, 11, 3, 12


def _parts(s: str) -> tuple[int, int, int] | None:
    code = ord(s) - 0xAC00
    return (code // 588, code % 588 // 28, code % 28) if 0 <= code < 11172 else None


def initial(s: str) -> str:
    """The syllable as written at the start of a word (두음 법칙): 녀→여, 료→요, 로→노."""
    p = _parts(s)
    if not p:
        return s
    cho, jung, jong = p
    if cho == _NIEUN and jung in (6, 12, 17, 20):  # ㅕㅛㅠㅣ
        cho = _IEUNG
    elif cho == _RIEUL and jung in (2, 6, 7, 12, 17, 20):  # ㅑㅕㅖㅛㅠㅣ
        cho = _IEUNG
    elif cho == _RIEUL and jung in (0, 1, 8, 11, 13, 18):  # ㅏㅐㅗㅚㅜㅡ
        cho = _NIEUN
    return chr(0xAC00 + cho * 588 + jung * 28 + jong)


def derive(word: str, primary: dict[str, str]) -> str:
    """The reading of a run of 한자 from the reading of each character: 두음 법칙 at its start, 렬·률 → 열·율 after a
    vowel or ㄴ, 不 → 부 before ㄷ and ㅈ. A character without a reading stays."""
    out: list[str] = []
    for i, c in enumerate(word):
        r = primary.get(c, c)
        if i == 0:
            r = initial(r)
        elif r in ("렬", "률"):
            prev = _parts(out[-1])
            if prev and prev[2] in (0, 4):
                r = initial(r)
        out.append(r)
    for i in range(len(word) - 1):
        nxt = _parts(out[i + 1])
        if word[i] == "不" and out[i] == "불" and nxt and nxt[0] in (_DIGEUT, _JIEUT):
            out[i] = "부"
    return "".join(out)


def primary_reading(readings: list[str]) -> str | None:
    """The one reading of a character listed under ``readings``, when they differ only by 두음 법칙 (女: 녀·여 → 녀)."""
    originals = [r for r in readings if not any(o != r and initial(o) == r for o in readings)]
    return originals[0] if len(originals) == 1 else None


def normalize(text: str) -> str:
    """Compatibility ideographs (the second code points of 樂, 金, 李 ...) as the unified characters; same length."""
    return "".join(unicodedata.normalize("NFC", c) if "豈" <= c <= "﫿" else c for c in text)


class _Data:
    def __init__(self, text: str) -> None:
        self.chars: dict[str, list[str]] = {}  # reading -> candidate characters, common first
        self.meanings: dict[tuple[str, str], str] = {}
        self.words: dict[str, list[str]] = {}  # reading -> words, common first
        self.readings: dict[str, str] = {}  # word -> reading
        readings: dict[str, list[str]] = {}
        fixed: dict[str, str] = {}
        section = ""
        rows: list[str] = []
        for line in text.split("\n"):
            if not line or line.startswith("#"):
                continue
            if line.startswith("@"):
                section = line[1:]
            elif section == "chars":
                key, meant, bare, rare = line.split("\t")
                shown = self.chars.setdefault(key, [])
                for entry in filter(None, meant.split(";")):
                    shown.append(entry[0])
                    self.meanings[entry[0], key] = entry[1:]
                shown.extend(bare)
                for c in [*shown, *rare]:
                    readings.setdefault(c, []).append(key)
            elif section == "primary":
                fixed.update((line[i], line[i + 1]) for i in range(0, len(line), 2))
            elif section == "words":
                rows.append(line)
        self.primary = {c: fixed.get(c) or primary_reading(r) or r[0] for c, r in readings.items()}
        for row in rows:
            word, _, reading = row.removeprefix("!").partition("=")
            reading = reading or derive(word, self.primary)
            self.words.setdefault(reading, []).append(word)
            if row[0] != "!":  # (another reading of the word: only for 한글 → 한자)
                self.readings[word] = reading


@lru_cache(maxsize=1)
def _data() -> _Data:
    return _Data(lzma.decompress(DATA.read_bytes()).decode("utf-8"))


def text_data() -> bytes:
    """The data as the text the editor reads (``GET /api/hanja``)."""
    return lzma.decompress(DATA.read_bytes())


def _run_reading(run: str, words: dict[str, str], primary: dict[str, str]) -> str:
    """One run of 한자: the longest words of the list, left to right; a character outside them by its own reading."""
    out = ""
    i = 0
    while i < len(run):
        for n in range(min(WORD_MAX, len(run) - i), 1, -1):
            reading = words.get(run[i:i + n])
            if reading:
                out += reading
                i += n
                break
        else:
            # a single character: derive it with the syllable before it (no 두음 법칙 inside a run)
            c = run[i]
            if i == 0:
                out = derive(run[:1], primary)
            else:
                r = primary.get(c, c)
                prev = _parts(out[-1])
                if r in ("렬", "률") and prev and prev[2] in (0, 4):
                    r = initial(r)
                out += r
            i += 1
    # 不 before ㄷ and ㅈ, across the pieces
    chars = list(out)
    for i in range(len(run) - 1):
        nxt = _parts(chars[i + 1])
        if run[i] == "不" and chars[i] == "불" and nxt and nxt[0] in (_DIGEUT, _JIEUT):
            chars[i] = "부"
    return "".join(chars)


def to_hangul(text: str) -> str:
    """``text`` with its 한자 in 한글 (the same number of characters). Words of the list give characters with several
    readings their reading there (音樂 음악, 娛樂 오락); otherwise the usual one is used. 한자 without a reading stay."""
    data = _data()
    plain = normalize(text)
    out: list[str] = []
    i = 0
    while i < len(plain):
        if plain[i] not in data.primary:
            out.append(text[i])
            i += 1
            continue
        j = i
        while j < len(plain) and plain[j] in data.primary:
            j += 1
        out.append(_run_reading(plain[i:j], data.readings, data.primary))
        i = j
    return "".join(out)


def candidates(hangul: str) -> list[str]:
    """The 한자 for a 한글 word or syllable, common ones first ([] when the list has none)."""
    data = _data()
    return list(data.words.get(hangul, []) if len(hangul) > 1 else data.chars.get(hangul, []))


def meaning(char: str, reading: str) -> str:
    """훈음 of ``char`` read as ``reading`` ('한수 한'), or just the reading when the data has no meaning."""
    m = _data().meanings.get((normalize(char), reading), "")
    return ", ".join(f"{g} {reading}" for g in m.split(",")) if m else reading
