"""Bad request bodies and corrupt files (randomized, see fuzz_lib.py for how to run more).

* Request bodies that are not a model (wrong JSON types, truncated or deeply nested JSON, NaN, impossible numbers) and
  paths that cannot be opened or saved to are answered with 400, nothing is written and the server keeps working.
* Damaged HWPX zips and HWP compound files (truncated, bit-flipped, zeroed, spliced, records with wrong tags, levels
  and sizes) are refused with a clean 400, or open and then save or are refused cleanly; opening never hangs and never
  gives a 500.
"""

from __future__ import annotations

import http.client
import io
import json
import random
import threading
import time
import zipfile
import zlib

import pytest

from fuzz_lib import Client, all_sources, seeds, synthetic_sources
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def raw_request(srv, method, path, body: bytes, headers: dict | None = None):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    head = {"Host": f"127.0.0.1:{port}", "X-OpenDocs-Token": srv.session.token, **(headers or {})}
    conn.request(method, path, body=body, headers=head)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


# -- request bodies -------------------------------------------------------------------------------------------------

DEEP = b'{"model": ' + b"[" * 200000 + b"]" * 200000 + b"}"
BAD_BODIES = [
    b"", b"{", b"[", b"null", b"[]", b"123", b'"x"', b"true", b'{"model": null}', b'{"model": []}', b'{"model": "x"}',
    b'{"model": {}}', b'{"model": {"sections": []}}', b'{"model": {"sections": [[]]}}',
    b'{"model": {"sections": [{"paragraphs": [[]]}]}}', b'{"model": {"sections": [{"paragraphs": []}]}}',
    b'{"model": {"sections": [{"paragraphs": [{"items": 5}]}]}}',
    b'{"model": {"sections": [{"paragraphs": [{"items": [7]}]}]}}',
    b'{"model": {"sections": [{"paragraphs": [{"items": [{"t": 5, "cs": 0}]}]}]}}',
    b'{"model": NaN}', b'{"model": {"sections": NaN}}', b"\xff\xfe\x00{", DEEP, b"[" * 500000, b'{"a":' * 100000,
    b'{"model": {"sections": [{"paragraphs": [{"items": [{"t": "x", "cs": 1e999}]}]}]}}',
    b'{"model": {"sections": [{"key": "sec1", "paragraphs": [{"key": "x1", "ps": 99999999999999999999, "st": 0, '
    b'"items": [{"t": "a", "cs": 0}]}]}]}}',
]


@pytest.mark.parametrize("body", BAD_BODIES, ids=[f"body{i}" for i in range(len(BAD_BODIES))])
def test_bad_save_bodies_are_refused(server, tmp_path, body):
    name, data, ext = synthetic_sources()[0]
    c = Client(data, ext, tmp_path, "d", session=server.session)
    before = c.path.read_bytes()
    status, answer = raw_request(server, "POST", f"/api/doc/{c.doc.id}/save", body)
    assert status == 400, (status, answer[:200])
    assert json.loads(answer)["error"]
    assert c.path.read_bytes() == before
    status, _ = raw_request(server, "GET", f"/api/doc/{c.doc.id}", b"")  # the server and the session are fine
    assert status == 200


@pytest.mark.parametrize("path", ["", "/", "/nonexistent/x.hwp", "/dev/null", "/dev/zero", ".", "\x00", "a" * 5000,
                                  "~", "~/does-not-exist.hwp"])
def test_bad_open_paths_are_refused(server, path):
    status, answer = raw_request(server, "POST", "/api/open", json.dumps({"path": path}).encode())
    assert status == 400, (status, answer[:200])


@pytest.mark.parametrize("value", [None, 1, [], {}, True, 1.5])
def test_open_path_must_be_a_string(server, value):
    status, _ = raw_request(server, "POST", "/api/open", json.dumps({"path": value}).encode())
    assert status == 400


@pytest.mark.parametrize("target", ["x.txt", "noext", "x.hwpx.bak", "/nonexistent/dir/x.hwpx", "x.HWPX/", "a\x00.hwpx"])
def test_bad_save_targets_are_refused(server, tmp_path, target):
    name, data, ext = synthetic_sources()[0]
    c = Client(data, ext, tmp_path, "d", session=server.session)
    where = target if target.startswith("/") else str(tmp_path / target)
    body = json.dumps({"model": c.wire(), "path": where})
    status, answer = raw_request(server, "POST", f"/api/doc/{c.doc.id}/save", body.encode())
    assert status in (200, 400), (status, answer[:200])
    if status == 400:
        assert sorted(p.name for p in tmp_path.iterdir()) == ["d.hwpx"]


# -- corrupt files --------------------------------------------------------------------------------------------------


def corrupt_bytes(data: bytes, rng: random.Random) -> tuple[bytes, str]:
    how = rng.choice(["truncate", "flip", "zero", "garbage", "dup", "swap", "head"])
    n = len(data)
    if how == "truncate":
        k = rng.randrange(n)
        return data[:k], f"truncate at {k}"
    out = bytearray(data)
    if how == "flip":
        for _ in range(rng.randint(1, 8)):
            out[rng.randrange(n)] ^= 1 << rng.randrange(8)
        return bytes(out), "bit flips"
    a = rng.randrange(n)
    b = min(n, a + rng.choice([1, 4, 16, 100, 1000]))
    if how == "zero":
        out[a:b] = bytes(b - a)
    elif how == "garbage":
        out[a:b] = bytes(rng.randrange(256) for _ in range(b - a))
    elif how == "dup":
        out[a:a] = out[a:b]
    elif how == "swap":
        c = rng.randrange(n)
        d = min(n, c + (b - a))
        out[a:b], out[c:d] = out[c:d], out[a:b]
    else:  # damage the first 600 bytes (zip local header / compound file header, FAT)
        for _ in range(rng.randint(1, 6)):
            out[rng.randrange(min(n, 600))] = rng.randrange(256)
    return bytes(out), how


def corrupt_records(data: bytes, rng: random.Random) -> tuple[bytes, str]:
    """An HWP file whose DocInfo or a section has damaged records (re-compressed, so the container is fine)."""
    f = HwpFile.open(data)
    streams = ["DocInfo"] + [s for s in f.cfb.streams() if s.startswith("BodyText/")]
    stream = rng.choice(streams)
    recs = list(f.records(stream))
    note = []
    for _ in range(rng.randint(1, 3)):
        if not recs:
            break
        i = rng.randrange(len(recs))
        r = recs[i]
        how = rng.choice(["tag", "level", "cut", "flip", "delete", "dup", "swap", "grow", "empty"])
        if how == "tag":
            recs[i] = R.Record(rng.choice([r.tag, rng.randrange(0x10, 0x1FF), 0]), r.level, r.data)
        elif how == "level":
            recs[i] = R.Record(r.tag, rng.choice([0, r.level + 2, 9, 1023]), r.data)
        elif how == "cut":
            recs[i] = R.Record(r.tag, r.level, r.data[: rng.randrange(len(r.data) + 1)])
        elif how == "flip" and r.data:
            d = bytearray(r.data)
            for _ in range(rng.randint(1, 4)):
                d[rng.randrange(len(d))] = rng.randrange(256)
            recs[i] = R.Record(r.tag, r.level, bytes(d))
        elif how == "delete":
            del recs[i]
        elif how == "dup":
            recs.insert(i, r)
        elif how == "swap":
            j = rng.randrange(len(recs))
            recs[i], recs[j] = recs[j], recs[i]
        elif how == "grow":
            recs[i] = R.Record(r.tag, r.level, r.data + bytes(rng.randrange(256) for _ in range(rng.randint(1, 40))))
        else:
            recs[i] = R.Record(r.tag, r.level, b"")
        note.append(f"{how}@{i}")
    blob = R.serialize_records(recs)
    f.cfb.write(stream, R.compress(blob) if f.header.compressed else blob)
    return f.cfb.to_bytes(), f"{stream}: {','.join(note)}"


def corrupt_zip_parts(data: bytes, rng: random.Random) -> tuple[bytes, str]:
    """A HWPX whose parts are damaged but whose zip container is fine."""
    src = zipfile.ZipFile(io.BytesIO(data))
    names = src.namelist()
    victim = rng.choice([n for n in names if n != "mimetype"] or names)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            blob = src.read(n)
            if n == victim:
                how = rng.choice(["truncate", "flip", "empty", "garbage", "drop"])
                if how == "drop":
                    continue
                if how == "truncate":
                    blob = blob[: rng.randrange(len(blob) + 1)]
                elif how == "flip" and blob:
                    b = bytearray(blob)
                    for _ in range(rng.randint(1, 5)):
                        b[rng.randrange(len(b))] = rng.randrange(256)
                    blob = bytes(b)
                elif how == "empty":
                    blob = b""
                elif how == "garbage":
                    blob = bytes(rng.randrange(256) for _ in range(rng.randint(1, 200)))
            zf.writestr(n, blob)
    return out.getvalue(), f"{victim} damaged"


def open_corrupt(srv, blob: bytes, ext: str, folder, tag: str) -> list[str]:
    path = folder / f"bad{abs(zlib.crc32(tag.encode()))}.{ext}"  # a name of its own: opened files are remembered by path
    path.write_bytes(blob)
    started = time.monotonic()
    try:
        status, answer = raw_request(srv, "POST", "/api/open", json.dumps({"path": str(path)}).encode())
    except TimeoutError:
        return [f"{tag}: opening hangs"]
    problems = []
    took = time.monotonic() - started
    if took > 20:
        problems.append(f"{tag}: opening took {took:.0f} s")
    if status == 400:
        return problems if json.loads(answer).get("error") else problems + [f"{tag}: 400 without a message"]
    if status != 200:
        return problems + [f"{tag}: open answered {status}: {answer[:150]!r}"]
    doc = json.loads(answer)
    # a document that opens can be saved again as it is, or is refused cleanly
    status, answer = raw_request(srv, "POST", f"/api/doc/{doc['id']}/save", json.dumps({"model": doc["model"]}).encode())
    if status not in (200, 400):
        problems.append(f"{tag}: saving the opened damaged file answered {status}: {answer[:150]!r}")
    return problems


def corrupt_sources():
    out = [s for s in synthetic_sources() if s[0] in ("syn0.hwpx", "syn1.hwpx", "syn0.hwp", "syn1.hwp")]
    names = ("reader_writer_sample1.hwpx", "tool_textextractor_Table.hwpx", "basic_그림.hwp", "basic_표.hwp",
             "basic_머리글꼬리글.hwp")
    return out + [s for s in all_sources() if s[0] in names]


CORRUPT = corrupt_sources()


@pytest.mark.parametrize("seed", seeds(2))
@pytest.mark.parametrize("source", CORRUPT, ids=[s[0] for s in CORRUPT])
def test_corrupt_files_fail_cleanly(server, tmp_path, source, seed):
    name, data, ext = source
    rng = random.Random(zlib.crc32(name.encode()) * 1000 + seed)
    problems = []
    for n in range(25):
        kind = rng.random()
        if ext == "hwp" and kind < 0.5:
            blob, note = corrupt_records(data, rng)
        elif ext == "hwpx" and kind < 0.4:
            blob, note = corrupt_zip_parts(data, rng)
        else:
            blob, note = corrupt_bytes(data, rng)
        problems += open_corrupt(server, blob, ext, tmp_path, f"{name} seed={seed} case {n} [{note}]")
    assert not problems, "\n".join(problems[:15])
