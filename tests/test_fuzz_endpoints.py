"""Randomized tests of the endpoints and readers of waves 7-8 (run more seeds with OPENDOCS_FUZZ_ITERATIONS=N, see
fuzz_lib.py; a failing case prints its seed and what was done):

* 메일 머지 data (``merge/source``): random CSV/TSV bytes in many encodings, odd and huge shapes (hundreds of columns,
  tens of thousands of rows, huge cells, NUL bytes) -- a source or a clean error, never another exception;
* ``merge``: odd field names in the template and in the data, ranges, modes, name fields, folders;
* ``insert`` (문서 끼워 넣기): every sample and made document into every kind of target, plus damaged copies: a payload
  that applies, saves and validates, or a clean refusal; the document is the same afterwards;
* ``distribution`` (배포용 문서로 저장): odd passwords, paths and flags; what was written validates and reopens;
* damaged 배포용 문서 (bit flips in the encrypted streams) and damaged HWP 3.0 files (the builder of hwp3_build.py): a
  clean 400, or a document, within a time limit;
* the formula language (js/formula.js) through node: deep nesting, huge numbers, cycles (formula_fuzz.mjs).
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import threading
import time
import zlib
from pathlib import Path

import pytest

import hwp3_build as B
from fuzz_lib import Client, all_sources, fresh_dir, png, seeds, synthetic_sources, validate
from fuzz_new import NEW_OPS, op_new_mailmerge
from fuzz_ops import random_ops
from merge_lib import CSV, make_template
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import merge as MG
from opendocs_hwp.app.server import ApiError, EditorServer, Session, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from test_editor_insertfile import check_file, insert, make_target, splice
from test_fuzz_corrupt import corrupt_bytes, open_corrupt, raw_request
from test_editor_server import request

TESTS = Path(__file__).parent


@pytest.fixture()
def server():
    srv = EditorServer(0)
    srv.session.keep_hwp_track = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def rng_of(name: str, seed: int) -> random.Random:
    return random.Random(zlib.crc32(name.encode()) * 1000 + seed)


# -- 메일 머지 data -------------------------------------------------------------------------------------------------

NAMES = ["이름", "회사", "금액", "a", "a", "", " ", "x" * 300, "😀", "열3", "{x}", "a b", "\t", "한 글", "0", "NUL\x00"]
ENCODINGS = ["utf-8", "utf-8-sig", "cp949", "euc-kr", "utf-16", "utf-16-le", "utf-16-be", "latin-1", "shift_jis", "ascii"]


def random_table(rng: random.Random) -> list[list[str]]:
    cols = rng.choice([1, 2, 3, 3, 5, 12, 60, 257, 300])
    rows = rng.choice([0, 1, 2, 5, 40, 3000, 25000]) if cols < 60 else rng.choice([0, 1, 4])
    header = [rng.choice(NAMES) for _ in range(cols)]
    body = []
    for _ in range(rows):
        n = cols + rng.choice([0, 0, 0, -1, 1, 2])
        row = []
        for _ in range(max(n, 0)):
            r = rng.random()
            row.append("" if r < 0.15 else str(rng.randint(0, 10**6)) if r < 0.4 else rng.choice(NAMES)
                       if r < 0.6 else "".join(chr(rng.randint(0xAC00, 0xD7A3)) for _ in range(rng.randint(1, 12))))
        body.append(row)
    if rng.random() < 0.05:
        body.append(["z" * rng.choice([20001, 200000, 3_000_000])])
    return [header] + body


def render(table: list[list[str]], rng: random.Random) -> str:
    delim = rng.choice([",", "\t", ";", "|", ",", ","])
    quote = rng.random() < 0.7
    eol = rng.choice(["\n", "\r\n", "\r", "\n"])
    lines = []
    for row in table:
        cells = []
        for c in row:
            if quote and (delim in c or '"' in c or "\n" in c or rng.random() < 0.1):
                c = '"' + c.replace('"', '""') + '"'
            cells.append(c)
        lines.append(delim.join(cells))
        if rng.random() < 0.02:
            lines.append("")
    text = eol.join(lines) + (eol if rng.random() < 0.7 else "")
    if rng.random() < 0.1:
        text = text.replace('"', '"""', 1)  # an unbalanced quote
    return text


def random_source_bytes(rng: random.Random) -> tuple[bytes, str, str]:
    r = rng.random()
    if r < 0.08:
        return bytes(rng.randrange(256) for _ in range(rng.choice([0, 1, 2, 3, 10, 500, 20000]))), "x.csv", "random bytes"
    if r < 0.12:
        return b"\xef\xbb\xbf" * rng.randint(1, 3), "x.csv", "bom only"
    text = render(random_table(rng), rng)
    enc = rng.choice(ENCODINGS)
    try:
        raw = text.encode(enc)
    except (UnicodeEncodeError, ValueError):
        raw = text.encode(enc, errors="replace")
    if rng.random() < 0.1:
        raw = raw[: rng.randrange(len(raw) + 1)]  # cut in the middle of a character
    if rng.random() < 0.05 and raw:
        raw = raw[:1] + b"\x00" + raw[1:]
    return raw, rng.choice(["a.csv", "a.tsv", "a.txt", "a", "a.CSV"]), enc


def check_source(src: MG.Source) -> list[str]:
    problems = []
    if not 1 <= len(src.fields) <= MG.MAX_FIELDS:
        problems.append(f"{len(src.fields)} fields")
    if len(set(src.fields)) != len(src.fields):
        problems.append("duplicate field names")
    if len(src.records) > MG.MAX_RECORDS:
        problems.append(f"{len(src.records)} records")
    if any(len(r) != len(src.fields) for r in src.records):
        problems.append("a record of another length")
    if any(len(c) > MG.MAX_CELL for r in src.records for c in r):
        problems.append("a cell past MAX_CELL")
    json.dumps(src.json())  # the answer of the endpoint
    return problems


@pytest.mark.parametrize("seed", seeds(40))
def test_random_data_files_are_a_source_or_a_clean_error(seed):
    rng = rng_of("source", seed)
    problems = []
    for n in range(6):
        raw, name, how = random_source_bytes(rng)
        started = time.monotonic()
        try:
            src = MG.read_text_source(raw, name)
        except MG.MergeError:
            continue
        except Exception as exc:  # noqa: BLE001
            problems.append(f"case {n} [{how}, {len(raw)} bytes]: {type(exc).__name__}: {exc}")
            continue
        problems += [f"case {n} [{how}]: {p}" for p in check_source(src)]
        if time.monotonic() - started > 20:
            problems.append(f"case {n} [{how}, {len(raw)} bytes]: took {time.monotonic() - started:.0f} s")
    assert not problems, f"seed {seed}\n" + "\n".join(problems[:10])


@pytest.mark.parametrize("seed", seeds(3))
def test_merge_source_endpoint_with_random_files(server, tmp_path, seed):
    rng = rng_of("source-http", seed)
    template = tmp_path / "t.hwpx"
    make_template(template)
    doc = server.session.open(str(template))
    url = f"/api/doc/{doc.id}/merge/source"
    problems = []
    for n in range(12):
        raw, name, how = random_source_bytes(rng)
        path = tmp_path / f"d{n}{Path(name).suffix}"
        path.write_bytes(raw)
        body = rng.choice([{"path": str(path)}, {"path": str(path)}, {"text": raw.decode("utf-8", "replace")},
                           {"path": str(path), "text": "a,b\n1,2"}, {"path": [1]}, {"text": 5}, {}, {"path": ""},
                           {"path": str(tmp_path)}, {"path": "\x00"}, {"text": "\ud800"}])
        started = time.monotonic()
        status, answer, _ = request(server, "POST", url, body)
        if status not in (200, 400):
            problems.append(f"case {n} [{how}] {str(body)[:60]}: status {status}")
        elif status == 400 and not (isinstance(answer, dict) and answer.get("error")):
            problems.append(f"case {n}: 400 without a message")
        if time.monotonic() - started > 30:
            problems.append(f"case {n}: took {time.monotonic() - started:.0f} s")
    assert not problems, f"seed {seed}\n" + "\n".join(problems)


# -- merge --------------------------------------------------------------------------------------------------------


def merge_cases(rng: random.Random, fields: list[str], folder: Path):
    """Request bodies of the merge endpoint, odd and sane."""
    rows = [fields, *[[str(rng.randint(0, 99)) for _ in fields] for _ in range(rng.randint(1, 5))]]
    text = "\n".join(",".join(r) for r in rows)
    base = {"source": {"text": text}, "mode": rng.choice(["document"] * 4 + ["files"] * 7 + [rng.choice(["x", None, 5])])}
    if base["mode"] == "files":
        base["folder"] = rng.choice([str(folder)] * 8 + ["", "/nonexistent/x", str(folder / "no"), "\x00", 3])
        base["nameField"] = rng.choice([None, fields[0], fields[0], fields[-1], "nope", 7, ""])
        base["format"] = rng.choice([None, "hwp", "hwpx", "hwp", "hwpx", "pdf", 1])
    if rng.random() < 0.4:
        base["range"] = rng.choice([{"from": 1, "to": 2}, {"from": 1, "to": 3}, {"from": 2, "to": 2}, {"from": 0, "to": 1}, {"from": 2, "to": 1}, {"from": "1", "to": 2},
                                    {"from": 1, "to": 10**9}, {"from": True, "to": 2}, {}, 3, {"from": -1, "to": 5}])
    return base


@pytest.mark.parametrize("seed", seeds(4))
def test_merge_endpoint_with_odd_fields_and_options(server, tmp_path, seed):
    rng = rng_of("merge", seed)
    problems = []
    for n in range(6):
        hwp = rng.random() < 0.5
        template = tmp_path / f"t{n}.{'hwp' if hwp else 'hwpx'}"
        make_template(template, hwp=hwp, sections=rng.choice([1, 2]))
        c = Client(template.read_bytes(), "hwp" if hwp else "hwpx", tmp_path, f"c{n}", session=server.session)
        for _ in range(rng.randint(0, 3)):  # more merge fields, with odd names
            op_new_mailmerge(c, rng)
        try:
            names = MG.field_names(c.wire())
        except Exception:  # noqa: BLE001
            names = []
        fields = [x for x in dict.fromkeys(names + ["이름", "회사", "금액"]) if x and "\x00" not in x][:6] or ["이름"]
        folder = tmp_path / f"out{n}"
        folder.mkdir()
        body = merge_cases(rng, fields, folder) | {"model": c.wire()}
        if rng.random() < 0.1:
            body["model"] = rng.choice([None, [], "x", {}, {"sections": []}])
        started = time.monotonic()
        held = json.dumps(server.session.payload(c.doc)["model"], sort_keys=True)
        status, answer, _ = request(server, "POST", f"/api/doc/{c.doc.id}/merge", body)
        tag = f"case {n} mode={body.get('mode')!r} fields={[f[:12] for f in fields]}"
        if json.dumps(server.session.payload(c.doc)["model"], sort_keys=True) != held or c.doc.restore_failures:
            problems.append(f"{tag}: the merge changed the template document in the session")
        if status not in (200, 400):
            problems.append(f"{tag}: status {status} {str(answer)[:160]}")
        elif status == 200:
            if body["mode"] == "files":
                for f in answer["files"]:
                    data = Path(f["path"]).read_bytes()
                    errs = validate(data, "hwp" if f["name"].endswith(".hwp") else "hwpx")
                    if errs:
                        problems.append(f"{tag}: {f['name']} invalid: {errs[:2]}")
                    try:
                        load(data).export()
                    except Exception as exc:  # noqa: BLE001
                        problems.append(f"{tag}: {f['name']} cannot be reopened: {exc}")
            elif "model" not in answer or answer["count"] < 1:
                problems.append(f"{tag}: merged document without a model")
        if time.monotonic() - started > 60:
            problems.append(f"{tag}: took {time.monotonic() - started:.0f} s")
    assert not problems, f"seed {seed}\n" + "\n".join(problems)


# -- 문서 끼워 넣기 ------------------------------------------------------------------------------------------------


def insert_sources(extra: list[tuple[str, bytes, str]]) -> list[tuple[str, bytes, str]]:
    out = [s for s in synthetic_sources() if s[0] in ("syn0.hwpx", "syn1.hwpx", "syn1.hwp")]
    out += [s for s in all_sources() if not s[0].startswith("syn") and s[0] != "distribution.hwp"]
    return out + extra


def run_insert(tmp: Path, name: str, data: bytes, ext: str, dst_fmt: str, rng: random.Random, tag: str) -> list[str]:
    problems = []
    src = tmp / f"s{zlib.crc32(tag.encode())}.{ext}"
    src.write_bytes(data)
    target = make_target(tmp, dst_fmt, f"t{zlib.crc32(tag.encode())}")
    sess = Session()
    doc = sess.open(str(target))
    options = {"char": rng.random() < 0.7, "para": rng.random() < 0.7, "style": rng.random() < 0.7, "page": rng.random() < 0.3}
    before = target.read_bytes()
    started = time.monotonic()
    try:
        payload, model = insert(sess, doc, src, **options)
    except ApiError:
        if target.read_bytes() != before:
            problems.append(f"{tag}: refused but the target changed")
        return problems
    except Exception as exc:  # noqa: BLE001
        return [f"{tag}: {type(exc).__name__}: {exc}"]
    if time.monotonic() - started > 60:
        problems.append(f"{tag}: took {time.monotonic() - started:.0f} s")
    # the editor puts the payload in, the next save writes it: it has to be accepted and valid
    merged = splice(model, payload, rng.choice([None, 0, 1]))
    try:
        sess.save(doc, json.loads(json.dumps(merged)), None)
    except ApiError as exc:
        problems.append(f"{tag}: the inserted result cannot be saved: {exc}")
        return problems
    except Exception as exc:  # noqa: BLE001
        return problems + [f"{tag}: saving the inserted result raised {type(exc).__name__}: {exc}"]
    try:
        check_file(target)
    except AssertionError as exc:
        problems.append(f"{tag}: the saved target is invalid: {str(exc)[:200]}")
    return problems


def hwp3_sources() -> list[tuple[str, bytes, str]]:
    cells = [(0, 0, 3000, 500, [B.Para(["가"])]), (3000, 0, 3000, 500, [B.Para(["나"])])]
    return [("old.hwp3", B.build([B.Para(["옛 문서"]), B.Para([B.table(cells)]), B.Para(["끝"])], compress=True), "hwp")]


@pytest.mark.parametrize("dst_fmt", ["hwpx", "hwp"])
def test_insert_every_sample_and_made_document(tmp_path, dst_fmt):
    problems = []
    rng = rng_of("insert", 0)
    for name, data, ext in insert_sources(hwp3_sources()):
        problems += run_insert(tmp_path, name, data, ext, dst_fmt, rng, f"{name}->{dst_fmt}")
    assert not problems, "\n".join(problems[:15])


@pytest.mark.parametrize("seed", seeds(2))
@pytest.mark.parametrize("dst_fmt", ["hwpx", "hwp"])
def test_insert_a_document_with_the_new_controls_and_damaged_files(tmp_path, dst_fmt, seed):
    rng = rng_of("insert-new", seed)
    problems = []
    source = None
    for name, data, ext in synthetic_sources():
        if name == f"syn1.{dst_fmt}":
            c = Client(data, ext, tmp_path, "src")
            random_ops(c, rng, 12, NEW_OPS)
            c.save()
            source = (c.path.read_bytes(), ext)
    data, ext = source
    problems += run_insert(tmp_path, "made", data, ext, dst_fmt, rng, f"new-controls->{dst_fmt} seed={seed}")
    for n in range(10):
        blob, note = corrupt_bytes(data, rng)
        problems += run_insert(tmp_path, "bad", blob, ext, dst_fmt, rng, f"damaged [{note}] #{n}->{dst_fmt} seed={seed}")
    assert not problems, "\n".join(problems[:15])


def test_insert_endpoint_bodies(server, tmp_path):
    doc = server.session.open(str(make_target(tmp_path, "hwpx")))
    src = tmp_path / "s.hwpx"
    src.write_bytes(HwpxDocument().to_bytes())
    url = f"/api/doc/{doc.id}/insert"
    for body in [{}, {"path": 5}, {"path": ""}, {"path": "\x00"}, {"path": str(tmp_path)}, {"path": str(src)},
                 {"path": str(src), "options": 3, "at": [], "defs": "x"}, {"path": str(src), "options": {}, "at": {"cs": "x"}},
                 {"path": str(src), "options": {"page": "yes"}, "at": {"cs": 0, "ps": 0, "st": 0}, "defs": {}, "bookmarks": 5},
                 {"path": str(src), "options": {}, "at": {"cs": 0, "ps": 0, "st": 0}, "defs": {"charShapes": 5}}]:
        status, answer, _ = request(server, "POST", url, body)
        assert status in (200, 400), (body, status, str(answer)[:200])


# -- 배포용 문서로 저장 ----------------------------------------------------------------------------------------------

PASSWORDS = [None, "", "a", "pw", "비밀 번호", "😀" * 20, "x" * 256, "x" * 257, "\x00", "a\nb", "\ud800", " ", 5, [], {"a": 1}, True]


@pytest.mark.parametrize("seed", seeds(3))
def test_distribution_save_with_odd_passwords_paths_and_flags(server, tmp_path, seed):
    rng = rng_of("dist", seed)
    problems = []
    for n in range(8):
        fmt = rng.choice(["hwpx", "hwp"])
        name, data, ext = rng.choice([s for s in synthetic_sources() if s[2] == fmt])
        c = Client(data, ext, tmp_path, f"d{n}", session=server.session)
        if rng.random() < 0.6:
            random_ops(c, rng, rng.randint(1, 6), NEW_OPS)
        out = tmp_path / f"out{n}.hwp"
        body = {"model": c.wire(), "path": rng.choice([str(out), str(out), str(out), str(c.path), "", "x.txt", str(tmp_path / "no" / "x.hwp"),
                                                    "\x00", str(tmp_path / "out.HWP"), 5, None]),
                "password": rng.choice(PASSWORDS), "noPrint": rng.choice([True, False, "yes", None]),
                "noCopy": rng.choice([True, False, 1])}
        before = c.path.read_bytes()
        held = json.dumps(server.session.payload(c.doc)["model"], sort_keys=True)
        raw = json.dumps(body).encode()
        status, answer = raw_request(server, "POST", f"/api/doc/{c.doc.id}/distribution", raw)
        tag = f"case {n} {fmt} password={body['password']!r:.20} path={str(body['path'])[-20:]!r}"
        if c.doc.restore_failures:
            problems.append(f"{tag}: the adapter could not be restored")
        if status not in (200, 400):
            problems.append(f"{tag}: status {status} {answer[:150]!r}")
            continue
        if c.path.read_bytes() != before:
            problems.append(f"{tag}: the open document's file changed")
        if status == 200:
            written = Path(json.loads(answer)["path"])
            blob = written.read_bytes()
            errs = [str(i) for i in validate_hwp(blob) if i.severity == "error"]
            if errs:
                problems.append(f"{tag}: invalid distribution document: {errs[:2]}")
            try:
                info = HwpFile.open(blob).distribution
                if info is None:
                    problems.append(f"{tag}: written file is not a distribution document")
                elif isinstance(body["password"], str) and body["password"] and not info.check_password(body["password"]):
                    problems.append(f"{tag}: the password does not check")
                reopened = Session().open(str(written))
                if not reopened.distribution:
                    problems.append(f"{tag}: reopened as an ordinary document")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{tag}: written file cannot be reopened: {type(exc).__name__}: {exc}")
        # the session still saves the document
        try:
            c.save()
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{tag}: save afterwards: {exc}")
    assert not problems, f"seed {seed}\n" + "\n".join(problems[:10])


def distribution_blob(rng: random.Random, tmp: Path) -> bytes:
    doc = HwpxDocument()
    for k in range(rng.randint(1, 5)):
        doc.add_paragraph(f"배포용 문서 {k} " + "가나다" * rng.randint(1, 30))
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    return HwpFile.open(doc.to_hwp_bytes()).to_distribution_bytes(password=rng.choice([None, "pw"]),
                                                                  no_copy=rng.random() < 0.5, no_print=rng.random() < 0.5)


@pytest.mark.parametrize("seed", seeds(3))
def test_damaged_distribution_documents_fail_cleanly(server, tmp_path, seed):
    rng = rng_of("dist-bad", seed)
    problems = []
    sample = [s for s in all_sources() if s[0] == "distribution.hwp"]
    for n in range(14):
        data = sample[0][1] if sample and rng.random() < 0.3 else distribution_blob(rng, tmp_path)
        out = bytearray(data)
        how = rng.choice(["flip", "flip", "stream", "truncate", "zero"])
        note = how
        if how == "stream":
            # inside the encrypted stream: find it by its name in the compound file and flip bytes of its sectors
            for _ in range(rng.randint(1, 6)):
                out[rng.randrange(len(out) // 2, len(out))] ^= 1 << rng.randrange(8)
        elif how == "flip":
            for _ in range(rng.randint(1, 12)):
                out[rng.randrange(len(out))] ^= 1 << rng.randrange(8)
        elif how == "truncate":
            out = out[: rng.randrange(len(out))]
        else:
            a = rng.randrange(len(out))
            out[a:a + rng.choice([4, 16, 256, 1024])] = bytes(min(len(out) - a, rng.choice([4, 16, 256, 1024])))
        problems += open_corrupt(server, bytes(out), "hwp", tmp_path, f"distribution seed={seed} case {n} [{note}]")
    assert not problems, "\n".join(problems[:10])


# -- HWP 3.0 -----------------------------------------------------------------------------------------------------


def random_hwp3(rng: random.Random) -> bytes:
    def text() -> str:
        return "".join(rng.choice("가나다라마바abc123 ,.") for _ in range(rng.randint(0, 20)))

    paras = []
    images = {}
    for _ in range(rng.randint(1, 8)):
        parts = [text()]
        r = rng.random()
        if r < 0.2:
            cells = [(0, 0, 3000, 500, [B.Para([text()])]), (3000, 0, 3000, 500, [B.Para([text()]), B.Para([text()])])]
            parts.append(B.table(cells))
        elif r < 0.35:
            images["BIN0001.PNG"] = ("PNG", png(6, 3))
            parts.append(B.picture("BIN0001.PNG", rng.choice([100, 3600]), rng.choice([100, 1800])))
        elif r < 0.45:
            parts.append(B.header_footer([B.Para([text()])], footer=rng.random() < 0.5))
        elif r < 0.55:
            parts.append(B.footnote([B.Para([text()])], endnote=rng.random() < 0.3))
        parts.append(text())
        paras.append(B.Para(parts, page_break=rng.random() < 0.1))
    return B.build(paras, compress=rng.random() < 0.5, end=rng.choice(["char", "short", "long"]), images=images or None,
                   styles=rng.choice([1, 2]))


@pytest.mark.parametrize("seed", seeds(4))
def test_random_hwp3_files_open_and_damaged_ones_fail_cleanly(server, tmp_path, seed):
    rng = rng_of("hwp3", seed)
    problems = []
    for n in range(10):
        data = random_hwp3(rng)
        tag = f"hwp3 seed={seed} case {n}"
        problems += open_corrupt(server, data, "hwp", tmp_path, tag + " intact")
        for k in range(3):
            if rng.random() < 0.5:
                blob, note = corrupt_bytes(data, rng)
            else:  # damage the body behind the 128-byte info block and 1008-byte summary
                out = bytearray(data)
                for _ in range(rng.randint(1, 6)):
                    out[rng.randrange(min(len(out), 1200), len(out))] = rng.randrange(256)
                blob, note = bytes(out), "body bytes"
            problems += open_corrupt(server, blob, "hwp", tmp_path, f"{tag} [{note}] #{k}")
    assert not problems, "\n".join(problems[:10])


def test_intact_random_hwp3_documents_convert_and_validate(tmp_path):
    from opendocs_hwp.hwp3 import convert_ex
    from opendocs_hwp.hwpx.validate import validate_hwpx

    rng = rng_of("hwp3-ok", 0)
    for n in range(25):
        out, _warnings = convert_ex(random_hwp3(rng))
        assert validate_hwpx(out) == [], n


# -- the formula language ------------------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("seed", seeds(3))
def test_formula_language_survives_random_input(seed):
    run = subprocess.run([shutil.which("node"), str(TESTS / "formula_fuzz.mjs"), str(seed + 1), "250"], capture_output=True,
                         text=True, timeout=180)
    assert run.returncode == 0, run.stderr[-500:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["total"] == 0, "\n".join(out["problems"][:8])
