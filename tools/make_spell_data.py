#!/usr/bin/env python3
"""Makes src/opendocs_hwp/spell/words.xz from mecab-ko-dic (Apache-2.0, see src/opendocs_hwp/spell/LICENSE.txt):

    python3 tools/make_spell_data.py /path/to/mecab-ko-dic-2.1.1-20180720

The source is the unpacked https://bitbucket.org/eunjeon/mecab-ko-dic/downloads/mecab-ko-dic-2.1.1-20180720.tar.gz
(SHA-256 SOURCE_SHA256). Only surface forms of 한글 are taken: no costs, no tags beyond the group below.

Groups (``@name`` then one word per line, sorted): ``nouns`` (nouns, pronouns, numerals, dependent nouns, roots,
names of places, groups and Wikipedia titles), ``names`` (people, at most 4 syllables), ``preds`` (stems of verbs and
adjectives), ``adverbs`` (adverbs, determiners, interjections), ``josa`` and ``endings`` (these two keep their leading
jamo, as in ``ㄴ다``). A noun of 4 syllables or more that is two other nouns of 2 or more is left out: the checker
takes compounds apart itself.
"""

from __future__ import annotations

import csv
import lzma
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "opendocs_hwp" / "spell" / "words.xz"
SOURCE_SHA256 = "fd62d3d6d8fa85145528065fabad4d7cb20f6b2201e71be4081a4e9701a5b330"

GROUPS = {
    "nouns": ["NNG", "NNP", "NP", "NR", "NNB", "NNBC", "XR", "Group", "Place", "Place-address", "Place-station",
              "Wikipedia", "CoinedWord", "Foreign"],
    "names": ["Person", "Person-actor"],
    "preds": ["VV", "VA", "VX"],
    "adverbs": ["MAG", "MAJ", "MM", "IC"],
    "josa": ["J"],
    "endings": ["EF", "EC", "ETM", "ETN"],
}
WORD = re.compile("^[가-힣]+$")
ENDING = re.compile("^[ㄱ-ㅎ]?[가-힣]*$")
NAME_MAX = 4


def surfaces(source: Path, files: list[str], pattern: re.Pattern) -> set[str]:
    out: set[str] = set()
    for name in files:
        with open(source / f"{name}.csv", encoding="utf-8", newline="") as f:
            out.update(row[0] for row in csv.reader(f) if row and row[0] and pattern.match(row[0]))
    return out


def compound(word: str, nouns: set[str]) -> bool:
    return len(word) >= 4 and any(word[:i] in nouns and word[i:] in nouns for i in range(2, len(word) - 1))


def main(path: str) -> None:
    source = Path(path)
    data = {g: surfaces(source, files, ENDING if g in ("josa", "endings") else WORD) for g, files in GROUPS.items()}
    nouns = data["nouns"]
    data["nouns"] = {w for w in nouns if not compound(w, nouns)}
    data["names"] = {w for w in data["names"] if 2 <= len(w) <= NAME_MAX and w not in data["nouns"]}
    text = "".join(f"@{g}\n" + "".join(f"{w}\n" for w in sorted(words)) for g, words in data.items())
    # a small dictionary window: reading the file must not take 64 MB
    filters = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 22}]
    OUT.write_bytes(lzma.compress(text.encode("utf-8"), filters=filters))
    print({g: len(w) for g, w in data.items()}, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
