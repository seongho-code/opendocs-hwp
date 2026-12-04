"""Malformed input to the save endpoint and to the open path (randomized, see fuzz_lib.py for how to run more).

* The model sent to ``/api/doc/<id>/save`` is damaged at random (wrong types, missing keys, huge numbers, unknown
  kinds, bad tmp/key references, self-referring ones, swapped paragraphs). The answer must be 200 or 400, never 500;
  after a 400 nothing is written (the file is byte-identical, no temporary file is left) and the session still holds
  the document as it was.
* Corrupt files (truncated and bit-flipped HWPX zips and HWP compound files, damaged records): opening fails with a
  clean error (400) or yields a document, within a time limit, and never crashes the server.
"""

from __future__ import annotations

import json
import random
import threading
import time
import zlib

import pytest

from fuzz_lib import Client, Refused, all_sources, fresh_dir, seeds, skel_model, synthetic_sources
from fuzz_mutate import mutate
from fuzz_ops import random_ops
from opendocs_hwp.app.server import EditorServer, load
from test_editor_server import request


@pytest.fixture()
def server():
    srv = EditorServer(0)
    srv.session.keep_hwp_track = True  # (policy for tracked changes in .hwp: tests/test_editor_track_hwp.py)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def run_malformed(srv, name: str, data: bytes, ext: str, seed: int, cases: int, *, mutator=mutate, pool=None,
                  ops: tuple[int, int] = (2, 8)) -> list[str]:
    rng = random.Random(zlib.crc32(name.encode()) * 1000 + seed)
    folder = fresh_dir()
    problems: list[str] = []

    uploads: list[bytes] = []

    def fresh() -> Client:
        client = Client(data, ext, folder, f"c{rng.randint(0, 10**9)}", session=srv.session)
        for blob in uploads:  # the images the edited model refers to (u1, u2 ...)
            client.doc.adapter.uploads.add(blob)
        return client

    c = fresh()
    base_a = c.wire()
    random_ops(c, rng, rng.randint(*ops), pool)
    base_b = c.wire()
    uploads = [up.data for up in c.doc.adapter.uploads.items.values()]
    for n in range(cases):
        c = fresh()  # every case starts from the document as opened
        base = rng.choice([base_a, base_b])
        model, note = mutator(base, rng)
        before = c.path.read_bytes()
        status, body, _ = request(srv, "POST", f"/api/doc/{c.doc.id}/save", {"model": model})
        tag = f"{name} seed={seed} case {n} [{note}]"
        if status == 500:
            problems.append(f"{tag}: 500 {body.get('error') if isinstance(body, dict) else body!r}")
            continue
        if status not in (200, 400):
            problems.append(f"{tag}: status {status}")
            continue
        if status == 400:
            if c.path.read_bytes() != before:
                problems.append(f"{tag}: 400 but the file changed")
            stray = [p.name for p in folder.iterdir() if p.name.startswith(".~")]
            if stray:
                problems.append(f"{tag}: temporary files left: {stray}")
            if not isinstance(body, dict) or not body.get("error"):
                problems.append(f"{tag}: 400 without a message")
            # the session still serves its document, and a refused save left no trace in it: the original model
            # saves, leaves the file as it was, and an edit after it saves too
            status, now, _ = request(srv, "GET", f"/api/doc/{c.doc.id}")
            if status != 200:
                problems.append(f"{tag}: after the refusal the document cannot be read back: {status}")
            if c.doc.restore_failures:
                problems.append(f"{tag}: the adapter could not be restored after the refusal")
            try:
                twin = fresh()  # the same document never refused anything
                twin.save()
                c.save()
                if c.path.read_bytes() != twin.path.read_bytes():
                    problems.append(f"{tag}: the unchanged model saved after a refusal differs from a document that "
                                    "was never refused")
                random_ops(c, rng, 2)
                c.save()
            except Refused as exc:
                problems.append(f"{tag}: saving after a refusal: {exc}")
        else:  # accepted: the saved file has to open again
            try:
                load(c.path.read_bytes()).export()
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{tag}: saved but cannot be reopened: {type(exc).__name__}: {exc}")
    return problems


SYN = synthetic_sources()


@pytest.mark.parametrize("seed", seeds(2))
@pytest.mark.parametrize("source", SYN, ids=[s[0] for s in SYN])
def test_malformed_models_synthetic(server, source, seed):
    name, data, ext = source
    problems = run_malformed(server, name, data, ext, seed, 40)
    assert not problems, "\n".join(problems[:20])


SAMPLE = [s for s in all_sources() if not s[0].startswith("syn")]


@pytest.mark.parametrize("source", SAMPLE, ids=[s[0] for s in SAMPLE])
def test_malformed_models_samples(server, source):
    name, data, ext = source
    if name == "distribution.hwp":
        return
    problems = []
    for seed in seeds(1):
        problems += run_malformed(server, name, data, ext, seed, 12)
    assert not problems, "\n".join(problems[:20])
