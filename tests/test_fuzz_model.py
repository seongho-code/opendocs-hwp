"""Randomized edits of the JSON model through the server's save path (see fuzz_lib.py for how to run more).

Every source document (synthetic ones and, with OPENDOCS_HWP_SAMPLES, every sample file) gets a few seeded sessions
of random edits (text, paragraphs, shapes, tables, pictures, shapes, equations, marks, notes, furniture, sections,
styles, tab definitions, tracked changes, captions) saved in rounds. After every save:

* the save succeeds, or is refused with a clean 400 (ApiError) -- never another exception;
* the saved bytes pass the validator and reopening gives the model that was sent (text and structure);
* the session's own re-export equals the reopened file;
* a second save without changes writes the same bytes;
and at the end HWPX <-> HWP conversions of the result keep text and structure.
"""

from __future__ import annotations

import io
import json
import random
import re
import zipfile
import zlib

import pytest

from fuzz_lib import (
    Client, Refused, all_sources, first_diff, read_only, flat_text, fresh_dir, rounds, seeds, skel_model, synthetic_sources,
    validate,
)
from fuzz_ops import random_ops
from opendocs_hwp.app import savecheck
from opendocs_hwp.app.server import ApiError, load
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.writer import hwpx_to_hwp


def run_session(name: str, data: bytes, ext: str, seed: int, *, convert: bool = True, pool=None) -> list[str]:
    """One random session; returns the list of problems found (empty when all invariants held)."""
    rng = random.Random(zlib.crc32(name.encode()) * 1000 + seed)
    folder = fresh_dir()
    try:
        c = Client(data, ext, folder, "doc")
    except ApiError as exc:  # password-protected or distribution documents are refused cleanly
        return [] if "not supported" in str(exc) else [f"{name}: cannot open: {exc}"]
    problems: list[str] = []
    tag = f"{name} seed={seed}"
    for rnd in range(rounds()):
        ops = random_ops(c, rng, rng.randint(1, 8), pool)
        where = f"{tag} round {rnd} ops={ops}"
        try:
            c.save()
        except Refused as exc:
            problems.append(f"{where}: refused: {exc}")
            break
        out = c.path.read_bytes()
        # a sample may come with problems 한글 accepts (dangling next styles): the save must only add none
        errors = savecheck.refusals(out, data)
        if errors:
            problems.append(f"{where}: validator: {errors[:3]}")
        again = load(out)
        reopened = json.loads(json.dumps(again.export()))
        diff = first_diff(skel_model(c.sent), skel_model(reopened, c.sent))
        if diff:
            problems.append(f"{where}: reopened differs: {diff}")
        diff = first_diff(skel_model(c.baseline), skel_model(reopened, c.baseline))
        if diff:
            problems.append(f"{where}: session export differs from the file: {diff}")
        for key in ("charShapes", "paraShapes", "tabDefs", "styles"):
            if len(c.sent.get(key, [])) != len(reopened.get(key, [])):
                problems.append(f"{where}: {key} count {len(c.sent.get(key, []))} -> {len(reopened.get(key, []))}")
        # the second save without changes keeps every byte
        try:
            c.save()
        except Refused as exc:
            problems.append(f"{where}: second save refused: {exc}")
            break
        if c.path.read_bytes() != out:
            problems.append(f"{where}: an unchanged second save changed the file")
    if convert and not problems:
        problems += check_conversions(tag, c.path.read_bytes(), c.format)
    return problems


def masters(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return b"".join(z.read(n) for n in z.namelist() if "masterpage" in n.lower())


def check_conversions(tag: str, data: bytes, fmt: str) -> list[str]:
    problems = []
    try:
        if fmt == "hwpx":
            there = hwpx_to_hwp(data)
            back = hwp_to_hwpx(there)
            mids = [("hwp", there), ("hwpx", back)]
        else:
            there = hwp_to_hwpx(data)
            back = hwpx_to_hwp(there)
            mids = [("hwpx", there), ("hwp", back)]
    except Exception as exc:  # a conversion that raises on a valid document is a bug
        if "scroll bar" in str(exc) and fmt == "hwpx":
            return []  # refused on purpose: HWP 5.0 cannot hold a scroll bar (formobj.SCROLLBAR_REFUSED)
        if "확장 바탕쪽" in str(exc) and fmt == "hwpx" and re.search(rb'type="(LAST|OPTIONAL)_PAGE"', masters(data)):
            return []  # refused on purpose: where HWP 5.0 keeps these master pages is not known
        return [f"{tag}: conversion raised {type(exc).__name__}: {exc}"]
    original = flat_text(load(data).export())
    for kind, blob in mids:
        errors = validate(blob, kind)
        if errors:
            problems.append(f"{tag}: converted {kind} invalid: {errors[:3]}")
            continue
        text = flat_text(load(blob).export())
        diff = first_diff(original, text)
        if diff:
            problems.append(f"{tag}: converted {kind} text differs: {diff}")
    return problems


SYN = [s for s in synthetic_sources()]


@pytest.mark.parametrize("seed", seeds(3))
@pytest.mark.parametrize("source", SYN, ids=[s[0] for s in SYN])
def test_random_edits_synthetic(source, seed):
    name, data, ext = source
    problems = run_session(name, data, ext, seed)
    assert not problems, "\n".join(problems)


SAMPLE = [s for s in all_sources() if not s[0].startswith("syn") and not read_only(s[1], s[2])]


@pytest.mark.parametrize("source", SAMPLE, ids=[s[0] for s in SAMPLE])
def test_random_edits_samples(source):
    name, data, ext = source
    problems = []
    for seed in seeds(1):
        problems += run_session(name, data, ext, seed)
    assert not problems, "\n".join(problems)
