"""Randomized tests of the features of waves 7-8 (fuzz_new.py):

* valid edits saved through the server like test_fuzz_model.py: every op builds what the editor builds, so each save
  must succeed, validate, reopen to the model that was sent and convert between the formats;
* damaged models (fuzz_mutate_new.py: wrong types, values out of range, dangling references, a missing or misplaced
  fieldEnd, duplicate names) sent to the save endpoint: 200 or 400 and never 500; after a 400 the file and the adapter
  are as before (test_fuzz_malformed.run_malformed checks that).
Run more seeds with OPENDOCS_FUZZ_ITERATIONS=N (see fuzz_lib.py)."""

from __future__ import annotations

import pytest

from fuzz_lib import all_sources, read_only, seeds, synthetic_sources
from fuzz_mutate_new import mutate_new
from fuzz_new import NEW_OPS
from test_fuzz_malformed import run_malformed, server  # noqa: F401  (the server fixture)
from test_fuzz_model import run_session

SYN = synthetic_sources()


@pytest.mark.parametrize("seed", seeds(4))
@pytest.mark.parametrize("source", SYN, ids=[s[0] for s in SYN])
def test_random_edits_of_new_controls_synthetic(source, seed):
    name, data, ext = source
    problems = run_session(name, data, ext, seed, pool=NEW_OPS)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("seed", seeds(2))
@pytest.mark.parametrize("source", SYN, ids=[s[0] for s in SYN])
def test_damaged_new_controls_synthetic(server, source, seed):  # noqa: F811
    name, data, ext = source
    problems = run_malformed(server, name, data, ext, seed, 40, mutator=mutate_new, pool=NEW_OPS, ops=(6, 14))
    assert not problems, "\n".join(problems[:20])


SAMPLE = [s for s in all_sources() if not s[0].startswith("syn") and not read_only(s[1], s[2])]


@pytest.mark.parametrize("source", SAMPLE, ids=[s[0] for s in SAMPLE])
def test_random_edits_of_new_controls_samples(source):
    name, data, ext = source
    problems = []
    for seed in seeds(1):
        problems += run_session(name, data, ext, seed, pool=NEW_OPS)
    assert not problems, "\n".join(problems)
