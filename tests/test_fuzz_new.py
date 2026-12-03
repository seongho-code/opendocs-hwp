"""Randomized edits of the features of waves 7-8 (fuzz_new.py), saved through the server like test_fuzz_model.py:
every op builds what the editor builds, so each save must succeed, validate, reopen to the model that was sent and
convert between the formats."""

from __future__ import annotations

import pytest

from fuzz_lib import seeds, synthetic_sources
from fuzz_new import NEW_OPS
from test_fuzz_model import run_session

SYN = synthetic_sources()


@pytest.mark.parametrize("seed", seeds(4))
@pytest.mark.parametrize("source", SYN, ids=[s[0] for s in SYN])
def test_random_edits_of_new_controls_synthetic(source, seed):
    name, data, ext = source
    problems = run_session(name, data, ext, seed, pool=NEW_OPS)
    assert not problems, "\n".join(problems)
