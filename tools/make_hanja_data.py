#!/usr/bin/env python3
"""Makes src/opendocs_hwp/hanja/hanja.xz from libhangul's hanja dictionary (BSD 3-clause, Choe Hwanjin):

    python3 tools/make_hanja_data.py /path/to/hanja.txt

The source is data/hanja/hanja.txt of https://github.com/libhangul/libhangul at commit SOURCE_COMMIT (SHA-256
SOURCE_SHA256). Its other data files (freq-*.txt) carry no licence text of their own and are not used.

Kept: every character with its readings; the meanings (훈, the first three); words of 2 to 4 characters of KS X 1001
한자, in the source's order (common first). Left out, to keep the file near 850 KB: words of 5 characters or more,
words with other characters, the few word meanings, the spellings that repeat a word without 두음 법칙 (녀자 for 여자),
and 4 character words that are two listed 2 character words giving the same result.

The format (UTF-8 text, xz): ``@chars`` lines ``reading TAB 字뜻,뜻;字뜻; TAB KS characters without meaning TAB other
characters``; ``@primary`` one line of (character, reading) pairs for characters with several readings; ``@words`` one
word per line, ``word=reading`` only when the reading does not follow from its characters, ``!`` before another reading
of a word that 한자 → 한글 does not use.
"""

from __future__ import annotations

import collections
import hashlib
import lzma
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opendocs_hwp import hanja  # noqa: E402

SOURCE_COMMIT = "7aa71a1477093f8e26598e702bb74a08d880bf51"
SOURCE_SHA256 = "b1004034589f1357daaea3534a6136f6b5ef825afa8779886b20f0b7908bbe3b"
MEANINGS = 3
# the usual reading where counting the word list gives another one (茶 is 다 in most compounds, 차 by itself)
USUAL = {"茶": "차", "畫": "화", "率": "률", "暴": "폭", "咽": "인"}


def ks_hanja(c: str) -> bool:
    b = c.encode("cp949", "ignore")
    return len(b) == 2 and 0xCA <= b[0] <= 0xFD and b[1] >= 0xA1


def main(path: str) -> None:
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        print("warning: not the recorded version of hanja.txt", file=sys.stderr)
    chars: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    words: list[tuple[str, str]] = []
    every: list[tuple[str, str]] = []  # every word of the source, for counting which words longer ones are made of
    header = []
    for line in raw.decode("utf-8").split("\n"):
        if line.startswith("#"):
            header.append(line)
            continue
        if not line:
            continue
        key, value, meant = line.split(":", 2)
        if len(key) == 1:
            if len(value) == 1:
                chars[key].append((value, meant))
            continue
        if len(key) == len(value):
            every.append((key, value))
        if len(key) == len(value) and 2 <= len(value) <= hanja.WORD_MAX and all(map(ks_hanja, value)):
            words.append((key, value))

    out = ["# 한자 readings, meanings and words for opendocs-hwp; see LICENSE.txt",
           f"# from libhangul data/hanja/hanja.txt, commit {SOURCE_COMMIT}, by tools/make_hanja_data.py", *header, "@chars"]
    readings: dict[str, list[str]] = collections.defaultdict(list)
    rank: dict[tuple[str, str], int] = {}
    for key, entries in chars.items():
        meant, bare, rare, seen = [], [], [], set()
        for place, (c, text) in enumerate(entries):
            if c in seen:
                continue
            seen.add(c)
            readings[c].append(key)
            rank[c, key] = place
            glosses = []
            for g in text.split(", "):
                g = g.strip()
                head, _, last = g.rpartition(" ")
                if head and (last == key or last in (hanja.initial(key), key)):
                    g = head
                elif head and len(last) == 1 and hanja.initial(last) == hanja.initial(key):
                    g = head
                if g and g not in glosses:
                    glosses.append(g)
            line = ",".join(glosses[:MEANINGS])
            assert not set(line) & set(";\t\n"), line
            if line:
                meant.append(c + line + ";")
            else:
                (bare if ks_hanja(c) else rare).append(c)
        out.append("\t".join([key, "".join(meant), "".join(bare), "".join(rare)]))

    # the reading of a character with several: the one the word list uses most inside words (where 두음 법칙 does not
    # apply), else at their start
    inside: collections.Counter = collections.Counter()
    first: collections.Counter = collections.Counter()
    for k, h in words:
        for i, (c, r) in enumerate(zip(h, k)):
            (inside if i else first)[c, r] += 1
    primary = {}
    fixed = []
    for c, rs in readings.items():
        only = hanja.primary_reading(rs)
        if only:
            primary[c] = only
            continue
        originals = [r for r in rs if not any(o != r and hanja.initial(o) == r for o in rs)] or rs

        def weight(r: str) -> tuple:
            forms = {r, hanja.initial(r)}
            return (sum(inside[c, f] for f in forms), sum(first[c, f] for f in forms), -rank[c, r])

        primary[c] = USUAL.get(c) or max(originals, key=weight)
        fixed.append(c + primary[c])
    out += ["@primary", "".join(fixed)]

    # The spellings the source lists for a word. Those that differ only by 두음 법칙 (녀자/여자, 비률/비율) are one: the one
    # that follows from the characters, else the one longer words use. Where different readings remain (自轉車 자전거/
    # 자전차, 暴惡 포악/폭악), the one longer words use most is how the 한자 is read, then the one that follows.
    def fold(k: str) -> str:
        return "".join(map(hanja.initial, k))

    support: collections.Counter = collections.Counter()
    for k, h in every:
        for n in range(2, min(hanja.WORD_MAX, len(h) - 1) + 1):
            for part, spelled in ((h[:n], k[:n]), (h[-n:], k[-n:])):
                support[part, spelled] += 1
                support[part, "~" + fold(spelled)] += 1
    spellings: dict[str, list[str]] = collections.defaultdict(list)
    for k, h in dict.fromkeys(words):
        spellings[h].append(k)
    chosen: dict[str, list[str]] = {}
    for h, ks in spellings.items():
        derived = hanja.derive(h, primary)
        groups: dict[str, list[str]] = collections.defaultdict(list)
        for k in ks:
            groups[fold(k)].append(k)
        best = {f: max(g, key=lambda k: (k == derived, k[0] == hanja.initial(k[0]), support[h, k])) for f, g in groups.items()}
        order = sorted(best, key=lambda f: (support[h, "~" + f], best[f] == derived), reverse=True)
        chosen[h] = [best[f] for f in order]
    words = [(k, h) for h, ks in chosen.items() for k in ks]

    # The source's word order says little about use. Common first: the words that more longer words start or end with,
    # then those of the more usual characters (the character lists are in order of use).
    def common(word: tuple[str, str]) -> tuple:
        k, h = word
        return (-support[h, k], sum(math.log(1 + rank.get((c, r), rank.get((c, hanja.initial(r)), 200))) for c, r in zip(h, k)))

    words.sort(key=lambda w: (w[0], *common(w), w[1]))
    by_reading: dict[str, list[str]] = collections.defaultdict(list)
    for k, h in words:
        by_reading[k].append(h)
    by_word = {h: ks[0] for h, ks in chosen.items()}
    out.append("@words")
    kept = 0
    for k, h in words:
        # ("!": another reading of a word, only for 한글 → 한자)
        out.append(("" if by_word[h] == k else "!") + (h if hanja.derive(h, primary) == k else f"{h}={k}"))
        kept += 1
    data = lzma.compress("\n".join(out).encode("utf-8") + b"\n", preset=9 | lzma.PRESET_EXTREME)
    hanja.DATA.write_bytes(data)
    print(f"{len(readings)} characters, {kept} words -> {hanja.DATA} ({len(data)} bytes)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
