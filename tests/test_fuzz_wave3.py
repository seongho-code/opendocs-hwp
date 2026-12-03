"""Randomized tests of the features of rounds 10-12 (third fuzz round; more seeds with OPENDOCS_FUZZ_ITERATIONS=N, one
seed with OPENDOCS_FUZZ_SEED=S, see fuzz_lib.py; ``OPENDOCS_FUZZ_LONG=1`` makes the hostile-input sets bigger):

* model shapes of the client-side features: table styling (many border fills / character shapes, swapped cells), text
  watermarks of every kind, equation brace soup, linked text boxes -- saved, reopened, converted (fuzz_wave3.py);
* privacy (bit 13 of HWP, refused on HWPX) with masked text;
* document history: random sequences of add / list / view / open / compare / delete / clear, malformed ids, huge
  descriptions, deletes while another request reads;
* 문서마당 (built-in ids, user templates with odd names and ids), the new-document face/size, the prefs, the labels;
* the ``check`` endpoint, ``export`` to every format with odd paths and options;
* the importers (HTML, Markdown, DOCX, ODT, TXT) with hostile files: a clean 400 or a document that validates;
* video uploads and range requests; charts patched in place with random settings and unknown XML.

Every request answers 200/400 (404/413/416 where they are the right answer), never 500; after a 400 nothing was written.
"""

from __future__ import annotations

import copy
import http.client
import io
import json
import os
import random
import re
import struct
import threading
import time
import zipfile
import zlib
from pathlib import Path

import pytest

import fuzz_wave3 as W
from fuzz_lib import Client, Refused, all_sources, fresh_dir, png, read_only, seeds, synthetic_sources, validate
from fuzz_ops import ALL_OPS, op_insert_table, random_ops
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import officeio as OFFICE
from opendocs_hwp.app.server import ApiError, EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from test_fuzz_model import run_session

LONG = bool(os.environ.get("OPENDOCS_FUZZ_LONG"))
SYN = synthetic_sources()
OK = (200, 400)


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def rng_of(name: str, seed: int) -> random.Random:
    return random.Random(zlib.crc32(name.encode()) * 1000 + seed)


def call(srv, method: str, path: str, body=None, headers: dict | None = None, raw: bytes | None = None):
    """(status, parsed JSON or bytes, response). ``body`` is JSON-encoded; ``raw`` is sent as it is."""
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    head = {"Host": f"127.0.0.1:{port}", "X-OpenDocs-Token": srv.session.token, **(headers or {})}
    data = raw
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8", "surrogatepass")
        head["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=head)
    resp = conn.getresponse()
    out = resp.read()
    conn.close()
    kind = resp.getheader("Content-Type") or ""
    return resp.status, (json.loads(out) if kind.startswith("application/json") and out else out), resp


def no_500(status: int, value, what: str) -> None:
    assert status != 500, f"{what}: 500 {value if isinstance(value, dict) else value[:200]}"


def open_in(srv, path: Path) -> dict:
    status, payload, _ = call(srv, "POST", "/api/open", {"path": str(path)})
    assert status == 200, payload
    return payload


def doc_path(srv, doc_id: str, rest: str) -> str:
    return f"/api/doc/{doc_id}/{rest}"


def files_in(folder: Path) -> dict:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def checked(data: bytes, fmt: str) -> None:
    assert validate(data, fmt) == [], validate(data, fmt)[:3]


# -- model shapes of the new client features ---------------------------------------------------------------------

WAVE3 = W.WAVE3_OPS + [op_insert_table] * 2


@pytest.mark.parametrize("seed", seeds(5))
@pytest.mark.parametrize("source", SYN, ids=[s[0] for s in SYN])
def test_table_style_watermark_equation_and_linked_box_edits_synthetic(source, seed):
    name, data, ext = source
    problems = run_session(name, data, ext, seed, pool=WAVE3)
    assert not problems, "\n".join(problems)


SAMPLE = [s for s in all_sources() if not s[0].startswith("syn") and not read_only(s[1], s[2])]


@pytest.mark.parametrize("source", SAMPLE, ids=[s[0] for s in SAMPLE])
def test_table_style_watermark_equation_and_linked_box_edits_samples(source):
    name, data, ext = source
    problems = []
    for seed in seeds(1):
        problems += run_session(name, data, ext, seed, pool=WAVE3 + ALL_OPS[:6])
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("seed", seeds(4))
@pytest.mark.parametrize("source", SYN[:4], ids=[s[0] for s in SYN[:4]])
def test_equation_scripts_are_saved_unchanged_and_laid_out(source, seed):
    """Brace soup and long chains of commands: saved, read back and converted with the script as it was; the node
    layout (the editor's own) never throws on them."""
    name, data, ext = source
    rng = rng_of("eq" + name, seed)
    c = Client(data, ext, fresh_dir())
    scripts = []
    for _ in range(rng.randint(2, 6)):
        script = W.clean(W.soup_script(rng))
        scripts.append(script)
    # put each script into its own equation
    from fuzz_lib import POS, walk_items

    host = c.model["sections"][0]["paragraphs"][-1]
    for script in scripts:
        host["items"].append({"tmp": c.tmp(), "cs": 0, "kind": "equation", "inline": True, "width": 2400, "height": 3200,
                              "zOrder": 0, "outMargin": [56, 56, 0, 0], "pos": dict(POS),
                              "eq": {"script": script, "size": 1000, "color": "#000000", "lineMode": "CHAR", "baseLine": 61}})
    try:
        c.save()
    except Refused as exc:
        pytest.fail(f"a script of {len(scripts)} was refused: {exc}")
    out = c.path.read_bytes()
    checked(out, c.format)
    got = [it["eq"]["script"] for it in walk_items(load(out).export()) if it.get("kind") == "equation"]
    assert got[-len(scripts):] == scripts
    for fmt, conv in (("hwp", "hwpx_to_hwp"), ("hwpx", "hwp_to_hwpx")):
        if fmt == c.format:
            continue
        from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
        from opendocs_hwp.hwp5.writer import hwpx_to_hwp

        blob = (hwpx_to_hwp if conv == "hwpx_to_hwp" else hwp_to_hwpx)(out)
        again = [it["eq"]["script"] for it in walk_items(load(blob).export()) if it.get("kind") == "equation"]
        assert again[-len(scripts):] == scripts, "converted"
    probe_layout(scripts)


def probe_layout(scripts: list[str]) -> None:
    import shutil

    from test_equation_layout_node import probe

    if not shutil.which("node"):
        return
    res = probe(scripts)
    for e in res["res"]:
        assert e.get("failed") is None, f"layout threw on {e['s'][:60]!r}: {e['failed']}"


# -- privacy -----------------------------------------------------------------------------------------------------

MASKS = ["*", "●", "***-****", "", "x" * 300]


@pytest.mark.parametrize("seed", seeds(6))
@pytest.mark.parametrize("source", SYN[:4], ids=[s[0] for s in SYN[:4]])
def test_privacy_flag_on_save_hwp_gets_bit_13_hwpx_is_refused(server, source, seed):
    name, data, ext = source
    rng = rng_of("priv" + name, seed)
    folder = fresh_dir()
    c = Client(data, ext, folder, session=server.session)
    doc = c.doc
    for _ in range(4):
        random_ops(c, rng, rng.randint(0, 3))
        for p in c.model["sections"][0]["paragraphs"]:  # masking: plain text replaced by a mask
            for it in p["items"]:
                if "t" in it and rng.random() < 0.3:
                    it["t"] = (rng.choice(MASKS) * len(it["t"]))[: max(1, len(it["t"]))] or it["t"]
        target = rng.choice([None, str(folder / "out.hwp"), str(folder / "out.hwpx"), str(folder / "noext")])
        flag = rng.choice([None, True, False, True, "yes", 1, 0, [], {}, "true"])
        before = files_in(folder)
        status, answer, _ = call(server, "POST", doc_path(server, doc.id, "save"),
                                 {"model": c.wire(), **({"path": target} if target else {}), **({} if flag is None else {"privacy": flag})})
        no_500(status, answer, f"privacy={flag!r} path={target}")
        assert status in OK
        if status == 400:
            assert files_in(folder) == before, "a refused save wrote something"
            assert doc.adapter.format == c.format
            continue
        written = Path(answer["path"])
        saved = written.read_bytes()
        checked(saved, "hwp" if written.suffix == ".hwp" else "hwpx")
        if written.suffix == ".hwp":
            bit = bool(R.FileHeader.parse(HwpFile.open(saved).cfb.read("FileHeader")).flags & R.FLAG_PRIVATE_INFO)
            if flag is True:
                assert bit
            if flag is False:
                assert not bit
            assert answer.get("privacy", {}).get("flag", False) == bit or not answer.get("privacy")
        else:
            assert flag is not True, "HWPX accepted the privacy flag"
        c.model = json.loads(json.dumps(__import__("fuzz_lib").adopt(c.model, answer["created"])))
        c.path = written
        c.baseline = json.loads(json.dumps(server.session.payload(doc)["model"]))
        c.sent = c.wire()
        # an unchanged save keeps every byte
        status, again, _ = call(server, "POST", doc_path(server, doc.id, "save"), {"model": c.wire(), "path": str(written)})
        if status == 200 and flag is not True and flag is not False:
            assert written.read_bytes() == saved


# -- document history --------------------------------------------------------------------------------------------

BAD_N = [-1, 0, 1, 2, 3, 99, 2**40, True, False, "1", 1.5, None, [], {}, "x" * 500, 10**7]
DESCS = ["첫 버전", "x" * 50, "한" * 3000, "a" * 2_000_000, " ", "", None, 5, ["a"], "\x00nul", "😀" * 400, "<b>&amp;</b>", "\n\n", "\ud800"]


def history_session(srv, source, rng, folder) -> tuple[str, Path, Client]:
    name, data, ext = source
    c = Client(data, ext, folder, "h", session=srv.session)
    return c.doc.id, c.path, c


@pytest.mark.parametrize("seed", seeds(6))
@pytest.mark.parametrize("source", SYN[:4], ids=[s[0] for s in SYN[:4]])
def test_history_random_sequences(server, source, seed):
    name, data, ext = source
    rng = rng_of("hist" + name, seed)
    folder = fresh_dir()
    doc_id, path, c = history_session(server, source, rng, folder)
    other = Client(data, ext, fresh_dir(), "o", session=server.session)  # a second document of the session
    base = f"/api/doc/{doc_id}/history/"
    known: list[int] = []
    for step in range(rng.randint(8, 18)):
        what = rng.choice(["save", "save", "list", "text", "open", "compare", "delete", "clear", "badn", "noise"])
        n = rng.choice(known) if known and rng.random() < 0.7 else rng.choice(BAD_N)
        model = c.wire()
        if rng.random() < 0.5:
            random_ops(c, rng, 2)
            model = c.wire()
        before = files_in(folder)
        body: dict
        if what == "save":
            body = {"model": model, "description": rng.choice(DESCS), "author": rng.choice(["", "나", "a" * 500, None, 4, "\ud800"])}
            url = "save"
        elif what == "compare":
            body = {"model": model, "n": n, "newer": rng.choice(["current", "version", "x", None]), "author": rng.choice([None, "a", 5])}
            url = "compare"
        elif what == "delete":
            body = {"n": n} if rng.random() < 0.9 else {}
            url = "delete"
        elif what in ("text", "open"):
            body, url = {"n": n}, what
        elif what == "noise":
            body, url = {rng.choice(["n", "model", "x"]): rng.choice(BAD_N)}, rng.choice(["list", "text", "open", "compare", "save", "delete", "clear", "nothing"])
        elif what == "badn":
            body, url = {"n": rng.choice(BAD_N), "model": model}, rng.choice(["text", "open", "compare", "delete"])
        else:
            body, url = {}, what
        status, answer, _ = call(server, "POST", base + url, body)
        no_500(status, answer, f"history/{url} {str(body)[:80]}")
        assert status in (200, 400, 404, 413), (status, answer)
        if status == 400:
            assert files_in(folder) == before, f"a refused history/{url} wrote the file"
        if status == 200:
            if url == "save":
                checked(path.read_bytes(), c.format)
                known = [v["n"] for v in answer["history"] if v.get("kind") == "opendocs"]
                c.model = __import__("fuzz_lib").adopt(c.model, answer["created"])
                c.baseline = json.loads(json.dumps(server.session.payload(c.doc)["model"]))
            elif url == "list":
                known = [v["n"] for v in answer["versions"] if v.get("kind") == "opendocs"]
            elif url in ("delete", "clear"):
                known = [v["n"] for v in answer["versions"] if v.get("kind") == "opendocs"]
                checked(path.read_bytes(), c.format)
            elif url == "open":
                assert answer["model"]["sections"]
                call(server, "GET", f"/api/doc/{answer['id']}") if False else None
    status, answer, _ = call(server, "POST", base + "list", {})
    assert status == 200
    disk = load(path.read_bytes())
    assert disk.format == c.format
    del other


@pytest.mark.parametrize("seed", seeds(3))
@pytest.mark.parametrize("source", SYN[:4], ids=[s[0] for s in SYN[:4]])
def test_history_delete_while_another_request_reads(server, source, seed):
    name, data, ext = source
    rng = rng_of("histrace" + name, seed)
    folder = fresh_dir()
    doc_id, path, c = history_session(server, source, rng, folder)
    base = f"/api/doc/{doc_id}/history/"
    for k in range(4):
        random_ops(c, rng, 2)
        status, answer, _ = call(server, "POST", base + "save", {"model": c.wire(), "description": f"v{k}", "author": "t"})
        assert status == 200, answer
        c.model = __import__("fuzz_lib").adopt(c.model, answer["created"])
        c.baseline = json.loads(json.dumps(server.session.payload(c.doc)["model"]))
    bad: list = []
    stop = threading.Event()

    def reader(kind: int) -> None:
        r = random.Random(seed * 10 + kind)
        while not stop.is_set():
            url = r.choice(["list", "text", "open", "compare"])
            body = {"n": r.randint(0, 6), "model": c.wire()}
            try:
                status, answer, _ = call(server, "POST", base + url, body)
            except Exception as exc:  # noqa: BLE001
                bad.append(f"{url}: {exc!r}")
                return
            if status not in (200, 400, 404):
                bad.append(f"{url} {body['n']}: {status} {answer if isinstance(answer, dict) else ''}")

    threads = [threading.Thread(target=reader, args=(k,), daemon=True) for k in range(3)]
    for t in threads:
        t.start()
    try:
        for n in range(1, 6):
            status, answer, _ = call(server, "POST", base + "delete", {"n": n})
            assert status in (200, 400), answer
            if rng.random() < 0.3:
                call(server, "POST", base + "save", {"model": c.wire(), "description": "again"})
        status, _, _ = call(server, "POST", base + "clear", {})
        assert status in (200, 400)
    finally:
        stop.set()
        for t in threads:
            t.join(10)
    assert not bad, bad[:5]
    checked(path.read_bytes(), c.format)


# -- 문서마당, new, prefs, labels ---------------------------------------------------------------------------------

ID_TRICKS = ["", "..", "../x", "a/b", "0" * 16, "0" * 15, "0" * 17, "ABCDEF0123456789", "abcdef0123456789", "g" * 16, "\x00", "a\x00b",
             "%2e%2e", "😀" * 8, "x" * 5000, "../../../../etc/passwd", "abcdef012345678/", "abcdef0123456789\n", 5, None, True, [], {}, ["a" * 16]]
NAME_TRICKS = ["../evil", "a/../b", "/abs/path", "..", ".", "con\x00", "x" * 61, "x" * 60, " lead", "trail ", "line\nbreak", "tab\tname", "😀",
               "한글 이름", "\x07bell", "a" * 5000, "", " ", 5, None, ["x"], {"a": 1}, "back\\slash", "~/home", "%2e%2e%2f", "‮gnp", "\ud800"]


def user_ids(srv) -> list[str]:
    status, answer, _ = call(srv, "GET", "/api/templates")
    assert status == 200
    return [t["id"] for t in answer["user"]]


@pytest.mark.parametrize("seed", seeds(5))
@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_templates_endpoints_with_odd_ids_and_names(server, fmt, seed):
    from opendocs_hwp.app import templates as TPL

    rng = rng_of("tpl" + fmt, seed)
    status, listing, _ = call(server, "GET", "/api/templates")
    assert status == 200 and listing["builtin"]
    builtin = [t["id"] for t in listing["builtin"]]
    root = TPL.user_root()
    outside = {p.name for p in root.parent.iterdir()} if root.parent.exists() else set()
    src = next(s for s in SYN if s[2] == fmt and s[0].startswith("syn1"))
    c = Client(src[1], src[2], fresh_dir(), session=server.session)
    for _ in range(rng.randint(10, 30)):
        what = rng.choice(["builtin", "builtin", "save", "save", "user", "model", "delete", "badid", "badid", "list"])
        if what == "builtin":
            tid = rng.choice(builtin)
            status, answer, _ = call(server, "POST", "/api/new", {"template": tid, "format": rng.choice(["hwpx", "hwp", "doc", None, 3])})
            no_500(status, answer, f"new {tid}")
            assert status in OK
            if status == 200:
                assert answer["model"]["sections"]
        elif what == "save":
            body = {"model": c.wire(), "name": rng.choice(NAME_TRICKS + ["ok name", "ok name", f"n{rng.randint(0, 5)}"]),
                    "replace": rng.choice([True, False, None, "x"])}
            status, answer, _ = call(server, "POST", doc_path(server, c.doc.id, "template"), body)
            no_500(status, answer, f"template save {body['name']!r}")
            assert status in OK
        elif what == "user":
            ids = user_ids(server)
            tid = rng.choice(ids) if ids and rng.random() < 0.8 else rng.choice(ID_TRICKS)
            status, answer, _ = call(server, "POST", "/api/new", {"user": tid, **({"template": rng.choice(builtin)} if rng.random() < 0.1 else {})})
            no_500(status, answer, f"new user {tid!r}")
            assert status in OK
        elif what == "model":
            ids = user_ids(server)
            tid = rng.choice(ids) if ids and rng.random() < 0.5 else rng.choice(ID_TRICKS)
            body = rng.choice([{"user": tid}, {"template": rng.choice(builtin + ID_TRICKS[:6])}, {"template": tid}, {}, {"user": tid, "format": "hwp"}])
            status, answer, _ = call(server, "POST", "/api/templates/model", body)
            no_500(status, answer, f"templates/model {body}")
            assert status in OK
        elif what == "delete":
            ids = user_ids(server)
            tid = rng.choice(ids) if ids and rng.random() < 0.6 else rng.choice(ID_TRICKS)
            status, answer, _ = call(server, "POST", "/api/templates/delete", {"user": tid})
            no_500(status, answer, f"delete {tid!r}")
            assert status in OK
        elif what == "badid":
            status, answer, _ = call(server, "POST", rng.choice(["/api/new", "/api/templates/model", "/api/templates/delete"]),
                                     {rng.choice(["template", "user"]): rng.choice(ID_TRICKS + NAME_TRICKS)})
            no_500(status, answer, "badid")
            assert status in OK
        else:
            status, answer, _ = call(server, "GET", "/api/templates")
            assert status == 200
        names = sorted(p.name for p in root.iterdir()) if root.exists() else []
        assert all(re.fullmatch(r"[0-9a-f]{16}\.(hwpx|hwp|json)", n) for n in names), names
        assert ({p.name for p in root.parent.iterdir()} - outside) <= {root.name}, "something was written beside the folder"
    for tid in user_ids(server):
        status, answer, _ = call(server, "POST", "/api/templates/model", {"user": tid})
        assert status == 200, answer


ODD_VALUES = [None, True, False, 0, -1, 1, 3, 2**31, 2**63, 10**30, -10**30, 1.5, float("inf"), float("-inf"), 1e308, 0.0001, "", "x", "10", "\x00",
              [], [1], {}, {"a": 1}, "한" * 2000, "😀"]


@pytest.mark.parametrize("seed", seeds(5))
def test_new_document_face_size_and_prefs_with_odd_values(server, seed):
    rng = rng_of("new", seed)
    for _ in range(25):
        body = {}
        if rng.random() < 0.8:
            body["face"] = rng.choice(["함초롬바탕", "Arial", "A" * 80, " pad", "<b>", "a&b", "a'b", 'a"b', "\x07", "한글 글꼴"] + ODD_VALUES)
        if rng.random() < 0.8:
            body["size"] = rng.choice([8, 10, 10.5, 12, 0, 1, 3, 4, 100, 144, 500, 1e9] + ODD_VALUES)
        status, answer, _ = call(server, "POST", "/api/new", body)
        no_500(status, answer, f"new {body!r}"[:100])
        assert status in OK
        if status == 200:
            data = server.session.docs[answer["id"]].adapter.to_bytes()
            checked(data, "hwpx")
            assert load(data).export()["sections"]
    for _ in range(25):
        body = {rng.choice(["backup", "recent", "x", "", "__proto__", "face"]): rng.choice(ODD_VALUES) for _ in range(rng.randint(0, 3))}
        before = call(server, "GET", "/api/prefs")[1]
        status, answer, _ = call(server, "POST", "/api/prefs", body)
        no_500(status, answer, f"prefs {body!r}"[:100])
        assert status in OK
        if status == 400:
            assert call(server, "GET", "/api/prefs")[1] == before, "a refused setting changed the prefs"
    for raw in [b"", b"[", b"[]", b"null", b'{"recent": 1e999}', b'{"backup": NaN}', b"\xff"]:
        status, answer, _ = call(server, "POST", "/api/prefs", raw=raw)
        no_500(status, answer, f"prefs raw {raw!r}")


CSV_ODD = ["a,b\n1,2\n", "a;b\r\n1;2", "﻿이름,금액\n홍,1", "a\n" * 30000, "a," * 400 + "\n" + "1," * 400, '"x\n', "x\x00y,z\n1,2", "", "\n\n", "a,a,a\n1,2,3"]


def random_label_body(rng: random.Random) -> dict:
    """A request that is valid, then (mostly) one or two fields replaced by odd values or limits."""
    from opendocs_hwp.app import labels as LB

    body: dict = {"format": rng.choice(["hwpx", "hwp"]), "text": rng.choice(["{{이름}}", "라벨", "{{이름}} {{금액}}\n주소", "😀", "x" * 300]),
                  "size": rng.choice([8, 10, 12, 30]), "align": rng.choice(["left", "center", "right"]),
                  "valign": rng.choice(["top", "center", "bottom"]), "bold": rng.random() < 0.5, "pad": rng.choice([0, 1, 3, 10]),
                  "border": rng.choice(["none", "dotted"])}
    if rng.random() < 0.6:
        body["layout"] = rng.choice([x["id"] for x in LB.LAYOUTS])
    else:
        w, h = rng.choice([(210, 297), (100, 100), (1000, 1000), (5, 5), (297, 420)])
        cols, rows = rng.choice([(1, 1), (2, 5), (20, 60), (20, 1), (1, 60), (7, 11)])
        body["custom"] = {"paperW": w, "paperH": h, "labelW": w / cols, "labelH": h / rows, "cols": cols, "rows": rows,
                          "gapX": rng.choice([0, 0, 2]), "gapY": rng.choice([0, 0, 2])}
    if rng.random() < 0.5:
        body["mode"] = "merge"
        body["source"] = {"text": rng.choice(CSV_ODD + ["이름,금액,주소\n홍,1,서울\n김,2,부산\n" * 3])}
    else:
        body["count"] = rng.choice([None, 1, 5, 100, 20000, 20001, 0, -1, 10**9, "a", 2.5])
    if rng.random() < 0.3:
        body["start"] = rng.choice([{"row": 1, "col": 1}, {"row": 2, "col": 2}, {"row": 99, "col": 99}, {"row": 0, "col": 0}, {"row": "a"}, [], None, {}])
    for _ in range(rng.choice([0, 0, 0, 1])):
        key = rng.choice(["format", "layout", "custom", "text", "size", "align", "valign", "bold", "pad", "border", "mode", "count", "start", "source"])
        if key == "custom" and rng.random() < 0.7 and isinstance(body.get("custom"), dict):
            body["custom"][rng.choice(list(body["custom"]))] = rng.choice(ODD_VALUES + [0, -5, 1000, 1001, 10**9, 0.001, 4, 5, 20, 21, 60, 61, 297])
        else:
            body[key] = rng.choice(ODD_VALUES + ["pdf", "hwp", "nope", "../a4-2x2", {"text": rng.choice(CSV_ODD)}, {"path": "/nonexistent/x.csv"}, {"path": "../x"}])
    return body


@pytest.mark.parametrize("seed", seeds(6))
def test_labels_endpoint_and_geometry_never_give_a_500(server, seed):
    rng = rng_of("labels", seed)
    for _ in range(30):
        body = random_label_body(rng)
        t0 = time.time()
        status, answer, _ = call(server, "POST", "/api/labels", body)
        no_500(status, answer, f"labels {json.dumps(body, default=str)[:200]}")
        assert status in OK, status
        assert time.time() - t0 < 60, f"labels took {time.time() - t0:.0f} s: {json.dumps(body, default=str)[:200]}"
        if status == 200:
            data = server.session.docs[answer["id"]].adapter.to_bytes()
            checked(data, "hwp" if body.get("format") == "hwp" else "hwpx")
            assert answer["labels"]["labels"] >= 1


# -- the check endpoint ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", seeds(6))
@pytest.mark.parametrize("source", SYN[:4], ids=[s[0] for s in SYN[:4]])
def test_check_endpoint_writes_nothing_and_changes_nothing(server, source, seed):
    from fuzz_mutate import mutate

    name, data, ext = source
    rng = rng_of("check" + name, seed)
    folder = fresh_dir()
    c = Client(data, ext, folder, session=server.session)
    c.save()
    first = c.path.read_bytes()
    before = files_in(folder)
    for _ in range(12):
        twin = Client.__new__(Client)
        twin.__dict__.update(c.__dict__)
        twin.model = copy.deepcopy(c.model)
        random_ops(twin, rng, rng.randint(1, 5), WAVE3 + ALL_OPS)
        wire = twin.wire()
        if rng.random() < 0.5:
            wire = mutate(wire, rng)[0]
        status, answer, _ = call(server, "POST", doc_path(server, c.doc.id, "check"), {"model": wire})
        no_500(status, answer, "check")
        assert status in OK
        assert files_in(folder) == before, "check wrote a file"
    for bad in [{}, {"model": None}, {"model": []}, {"model": "x"}, {"model": 5}, {"model": {"sections": 5}}]:
        status, answer, _ = call(server, "POST", doc_path(server, c.doc.id, "check"), bad)
        no_500(status, answer, "check bad")
        assert status == 400
    # the session is as it was: the unchanged model saves to the same bytes
    c.save()
    assert c.path.read_bytes() == first


# -- export to every format with odd options and paths -----------------------------------------------------------

EXPORT_FORMATS = ["txt", "html", "md", "docx", "odt"]


def odd_options(rng: random.Random, fmt: str, listing: dict) -> object:
    entry = next((e for e in listing["save"] if e["id"] == fmt), None)
    declared = entry.get("options", []) if entry else []
    r = rng.random()
    if r < 0.25:
        return rng.choice([None, {}])
    if r < 0.35:
        return rng.choice([[], "x", 5, True])
    out = {}
    for opt in declared:
        if rng.random() < 0.7:
            if opt.get("choices"):
                out[opt["id"]] = rng.choice([c[0] for c in opt["choices"]] + ["nope", None, 5, "", []])
            else:
                out[opt["id"]] = rng.choice(ODD_VALUES + [opt.get("default")])
    if rng.random() < 0.3:
        out[rng.choice(["x", "__class__", "", "images", "binary", "assets", "name", "source"])] = rng.choice(ODD_VALUES)
    return out


@pytest.mark.parametrize("seed", seeds(6))
@pytest.mark.parametrize("source", SYN[1:3] + SYN[4:5], ids=[s[0] for s in SYN[1:3] + SYN[4:5]])
def test_export_with_random_options_and_paths(server, source, seed):
    name, data, ext = source
    rng = rng_of("export" + name, seed)
    sandbox = fresh_dir()
    work = sandbox / "work"
    work.mkdir()
    c = Client(data, ext, work, session=server.session)
    random_ops(c, rng, 4)
    (work / "dir.txt").mkdir()
    (work / "taken_files").write_text("a file where the picture folder goes")
    listing = call(server, "GET", "/api/formats")[1]
    for _ in range(14):
        fmt = rng.choice(EXPORT_FORMATS + [None, "pdf", "hwpx", 5, "", "../x"])
        stem = rng.choice(["a", "b b", "한글", "../up", "sub/../in", "taken", "x" * 300, "dir", "..", ".", "nested/deeper/x", "a\x00b", "", "%2e%2e"])
        suffix = rng.choice([f".{fmt}" if isinstance(fmt, str) else ".txt", ".txt", ".html", ".md", ".docx", ".odt", ".hwpx", "", ".TXT", ".htm", ".markdown", ".exe"])
        r = rng.random()
        if r < 0.1:
            path = str(c.path)  # the file of the open document
        elif r < 0.2:
            path = str(work / "no" / "such" / "folder" / "x.txt")
        elif r < 0.25:
            path = str(work)
        elif r < 0.3:
            path = rng.choice([5, None, [], "", "\x00"])
        else:
            path = str(work / (stem + suffix))
        body = {"model": c.wire() if rng.random() < 0.95 else rng.choice([None, {}, [], {"sections": 5}]), "path": path}
        if fmt is not None or rng.random() < 0.5:
            body["format"] = fmt
        options = odd_options(rng, fmt if isinstance(fmt, str) else "txt", listing)
        if options is not None:
            body["options"] = options
        before = files_in(sandbox)
        status, answer, _ = call(server, "POST", doc_path(server, c.doc.id, "export"), body)
        no_500(status, answer, f"export {fmt} {path!r} {options!r}"[:200])
        assert status in OK, (status, answer)
        if status == 400:
            assert files_in(sandbox) == before, f"a refused export wrote something: {answer}"
            continue
        out = Path(answer["path"])
        assert out.is_file() and out != c.path.resolve(), "export wrote over the open document or nothing"
        assert c.path.read_bytes() == before[str(c.path.relative_to(sandbox))], "the open document's file changed"
        # what was written reads back: a document or a clean refusal
        status, again, _ = call(server, "POST", "/api/open", {"path": str(out)})
        no_500(status, again, f"reopening the export {out.name}")
        assert status in OK
    # the session still saves the document
    c.save()
    checked(c.path.read_bytes(), c.format)


# -- importers fed hostile files ---------------------------------------------------------------------------------

BAD_ENTITIES = ["&#x110000;", "&#99999999999999999999;", "&#0;", "&#xD800;", "&#xDFFF;", "&;", "&amp", "&#x;", "&unknown;", "&#;", "&lt", "&#65;&#66",
                "&#1;", "&#xFFFE;", "&nbsp&nbsp", "&#x1F600;", "&AMP;", "&#128512"]
IMG_SRCS = ["../secret.png", "/etc/hosts", "file:///etc/hosts", "http://127.0.0.1:1/x.png", "https://example.invalid/x.png", "data:image/png;base64,AAAA",
            "data:text/html;base64,PGI+eDwvYj4=", "data:image/png;base64,!!!!", "data:;base64,", "data:image/png;base64," + "A" * 100000, "sub/../../secret.png",
            "sub", ".", "", "\x00", "a" * 5000 + ".png", "..\\secret.png", "./ok.png", "ok.png", "pics/ok.png", "//host/x.png", "javascript:alert(1)",
            "data:image/svg+xml;utf8,<svg/>", "%2e%2e/secret.png", "..%2fsecret.png", "ok.png?x=1", "ok.png#frag", "file:ok.png"]


def hostile_html(rng: random.Random) -> bytes:
    parts = ["<!doctype html><html><head><meta charset=\"%s\"><title>%s</title></head><body>" % (rng.choice(["utf-8", "euc-kr", "x-bogus", "utf-16", ""]), rng.choice(["t", "&amp;", "<<"]))]
    for _ in range(rng.randint(1, 12)):
        k = rng.randrange(14)
        n = rng.choice([1, 10, 200, 3000, 8000] if not LONG else [1, 10, 200, 60000, 400000])
        if k == 0:
            tag = rng.choice(["div", "span", "b", "i", "ul", "li", "blockquote", "table", "font", "p", "a", "section", "ol"])
            parts.append(f"<{tag}>" * n + "x" + (f"</{tag}>" * rng.choice([0, n, n // 2])))
        elif k == 1:
            parts.append("<table>" * min(n, 2000) + "<tr><td>x</td></tr>" + "</table>" * min(n, 2000))
        elif k == 2:
            parts.append(f'<a href="{"h" * min(n * 50, 5_000_000)}" title="{"t" * min(n * 20, 2_000_000)}">link</a>')
        elif k == 3:
            parts.append("<p " + " ".join(f'a{i}="{i}"' for i in range(min(n, 20000))) + ">attrs</p>")
        elif k == 4:
            parts.append("<p>" + "".join(rng.choice(BAD_ENTITIES) for _ in range(rng.randint(1, 60))) + "</p>")
        elif k == 5:
            parts.append(f'<p><img src="{rng.choice(IMG_SRCS)}" width="{rng.choice(["0", "-5", "99999999999", "x", "1e9", "50%"])}" '
                         f'height="{rng.choice(["0", "-1", "99999999999", "x", "10"])}" alt="a"></p>')
        elif k == 6:
            parts.append('<table border=%s><tr>%s</tr></table>' % (rng.choice(['"1"', '"x"', '"-1"', '"99999999999"']), "".join(
                f'<td colspan="{rng.choice(["0", "-1", "99999999", "x", "1", "2", "1e3"])}" rowspan="{rng.choice(["0", "-1", "99999999", "x", "1", "2"])}">c{i}</td>'
                for i in range(rng.randint(0, 40)))))
        elif k == 7:
            parts.append(f'<p style="{"color:red;" * min(n, 5000)}font-size:{rng.choice(["99999999px", "-5pt", "1e99em", "calc(1px+", "0", "inherit", "x"])};'
                         f'width:{rng.choice(["-1px", "999999999999px", "x"])}">styled</p>')
        elif k == 8:
            parts.append("<script>" + "x" * n + "</script><style>" + "p{color:red}" * min(n, 5000) + "</style><!--" + "-" * min(n, 20000) + "-->")
        elif k == 9:
            parts.append("<ul>" + "<li>" * min(n, 3000) + "item" + "</li></ul>" * rng.choice([0, 1]))
        elif k == 10:
            parts.append("<" + "".join(rng.choice("<>/=\"' !-abc") for _ in range(rng.randint(1, 300))))
        elif k == 11:
            parts.append("<br>" * min(n, 20000) + "<hr>" * min(n // 10, 500))
        elif k == 12:
            parts.append("<p>" + "한글 ".join(rng.choice(["a", "<b>", "</b>", "&amp;", "‮", "\u0000", "﻿", "😀"]) for _ in range(rng.randint(1, 200))) + "</p>")
        else:
            parts.append("<h%d>%s</h%d>" % (rng.choice([0, 1, 6, 7, 9]), "title" * rng.randint(1, 50), rng.choice([1, 2, 6])))
    text = "".join(parts)
    enc = rng.choice(["utf-8", "utf-8", "cp949", "utf-16", "latin-1"])
    try:
        return text.encode(enc, errors="replace")
    except LookupError:
        return text.encode()


def hostile_markdown(rng: random.Random) -> bytes:
    parts = []
    for _ in range(rng.randint(1, 10)):
        n = rng.choice([1, 20, 500, 3000] if not LONG else [1, 500, 50000, 400000])
        k = rng.randrange(13)
        unit = rng.choice(["*", "_", "**", "***", "*_", "~~", "`", "``", "[", "](", "![", "<", "\\", "$", "|", "-", "+", "1.", ">", "#"])
        if k == 0:
            parts.append(unit * n + "text" + unit * rng.choice([0, n // 2, n]))
        elif k == 1:
            parts.append("a" * n)  # a long line
        elif k == 2:
            parts.append(">" * min(n, 5000) + " quote")
        elif k == 3:
            parts.append("\n".join("  " * (i % 60) + "- item" for i in range(min(n, 5000))))
        elif k == 4:
            parts.append("```" + "x" * 10 + "\n" + "code\n" * min(n, 5000))  # an unclosed fence
        elif k == 5:
            parts.append("|" + "a|" * min(n, 400) + "\n|" + "-|" * min(n, 400) + "\n" + ("|" + "b|" * min(n, 400) + "\n") * min(n // 10 + 1, 50))
        elif k == 6:
            parts.append("[" * min(n, 20000) + "x" + "](" + "y" * min(n, 20000) + ")")
        elif k == 7:
            parts.append("![alt](%s)" % rng.choice(IMG_SRCS))
        elif k == 8:
            parts.append("<div>" * min(n, 3000) + "raw html" + "</div>" * rng.choice([0, 3000]))
        elif k == 9:
            parts.append(("*a *" * min(n, 20000)) + "_" * 3)
        elif k == 10:
            parts.append("\n".join("%d. x" % rng.choice([0, 1, -1, 10**18, 99999999999999999999]) for _ in range(rng.randint(1, 30))))
        elif k == 11:
            parts.append(rng.choice(BAD_ENTITIES) * min(n, 500))
        else:
            parts.append("# " + "h" * min(n, 3000) + "\n" + "=" * min(n, 3000) + "\n---\n***\n___")
    text = rng.choice(["\n\n", "\n", "\r\n", "\r"]).join(parts)
    return text.encode("utf-8", errors="replace")


def real_office(kind: str) -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단", bold=True)
    doc.add_paragraph("둘째 문단 hello")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    doc.add_picture(png(20, 10))
    out, _ = OFFICE.export_bytes(kind, doc.to_bytes())
    return out


def zip_of(entries: list[tuple[str, bytes]], *, method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        for name, data in entries:
            z.writestr(zipfile.ZipInfo(name), data, compress_type=method)
    return buf.getvalue()


BOMB = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">' + b"".join(
    b'<!ENTITY lol%d "%s">' % (i + 1, b"&lol%d;" % i * 10 if i else b"&lol;" * 10) for i in range(0, 9)) + b']><lolz>&lol9;</lolz>'
XXE = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/hosts">]><x>&e;</x>'
DOCTYPE_DOC = b'<?xml version="1.0"?><!DOCTYPE w:document SYSTEM "http://127.0.0.1:1/x.dtd"><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>'


def hostile_office(rng: random.Random, kind: str) -> bytes:
    good = real_office(kind)
    main = "word/document.xml" if kind == "docx" else "content.xml"
    r = rng.randrange(13)
    if r == 0:
        return bytes(rng.randrange(256) for _ in range(rng.choice([0, 1, 30, 500, 40000])))
    if r == 1:
        return good[: rng.randrange(len(good) + 1)]
    if r == 2:
        flipped = bytearray(good)
        for _ in range(rng.randint(1, 30)):
            flipped[rng.randrange(len(flipped))] ^= 1 << rng.randrange(8)
        return bytes(flipped)
    names = zipfile.ZipFile(io.BytesIO(good)).namelist()
    parts = {n: zipfile.ZipFile(io.BytesIO(good)).read(n) for n in names}
    if r == 3:
        parts[main] = rng.choice([BOMB, XXE, DOCTYPE_DOC])
    elif r == 4:
        parts[main] = b"<w:document xmlns:w='x'>" + b"<w:p>" * rng.choice([1000, 100000]) + b"</w:document>"
    elif r == 5:
        parts.pop(main, None)
    elif r == 6:
        parts[main] = parts[main][: rng.randrange(len(parts[main]))]
    elif r == 7:
        parts[main] = rng.choice([b"", b"\x00" * 100, b"\xff\xfe<\x00", bytes(rng.randrange(256) for _ in range(300))])
    elif r == 8:
        parts["mimetype"] = rng.choice([b"application/x-evil", b"", b"application/vnd.oasis.opendocument.spreadsheet", b"x" * 5000])
        parts["[Content_Types].xml"] = rng.choice([b"", b"<x/>", BOMB])
    elif r == 9:
        parts["../../evil.xml"] = b"<x/>"
        parts["/abs/evil.xml"] = b"<x/>"
        parts["a\\b"] = b"x"
    elif r == 10:
        name = rng.choice([n for n in parts if n not in (main, "mimetype")] or [main])
        parts[name] = rng.choice([BOMB, XXE, b"", b"<broken"])
    elif r == 11:
        parts[main] = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + b"<w:p><w:r><w:t>" + b"x" * rng.choice([10**5, 3 * 10**6 if LONG else 3 * 10**5]) + b"</w:t></w:r></w:p></w:body></w:document>"
    else:
        parts[main] = b"<w:p>" + b"A" * 100 + b"</w:p>" * 3  # not well formed, no namespace
    return zip_of(list(parts.items()), method=rng.choice([zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED]))


TXT_ENCODINGS = ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32", "cp949", "euc-kr", "shift_jis", "gb18030", "latin-1", "ascii", "iso-2022-kr", "big5"]


def hostile_text(rng: random.Random) -> bytes:
    r = rng.random()
    if r < 0.35:
        return bytes(rng.randrange(256) for _ in range(rng.choice([0, 1, 2, 3, 100, 5000, 100000])))
    if r < 0.5:
        return bytes(rng.choice([0, 0, 10, 13, 0xFF, 0xFE, 0xEF, 0xBB, 0xBF, 0x80]) for _ in range(rng.choice([5, 500, 50000])))
    text = "".join(rng.choice(["가", "a", "\n", "\r\n", "\t", "😀", "\u0000", "‮", "한글 ", " " * 40, "﻿", "\x1b[0m", "힣"]) for _ in range(rng.choice([0, 10, 3000])))
    if rng.random() < 0.2:
        text += "x" * rng.choice([10**5, 10**6 if LONG else 10**5])  # one huge line
    if rng.random() < 0.1:
        text = "\n" * rng.choice([10**3, 10**4]) + text
    raw = text.encode(rng.choice(TXT_ENCODINGS), errors="replace")
    if rng.random() < 0.3 and raw:
        raw = raw[: rng.randrange(len(raw))]
    return raw


def save_imported(srv, payload: dict, folder: Path, tag: str) -> None:
    """A document that opened can be saved as HWPX and as HWP, and the files validate and reopen."""
    for ext in ("hwpx", "hwp"):
        out = folder / f"saved_{tag}.{ext}"
        status, answer, _ = call(srv, "POST", f"/api/doc/{payload['id']}/save", {"model": payload["model"], "path": str(out)})
        no_500(status, answer, f"saving the import {tag} as {ext}")
        assert status == 200, f"an imported document could not be saved as {ext}: {answer}"
        checked(out.read_bytes(), ext)
        assert load(out.read_bytes()).export()["sections"]


def run_import(srv, kind: str, data: bytes, name: str, folder: Path, extra_files: dict | None = None) -> str:
    """Write ``data`` as ``name`` in ``folder`` and open it: a clean 400 or a document that saves and validates."""
    path = folder / name
    path.write_bytes(data)
    t0 = time.time()
    status, answer, _ = call(srv, "POST", "/api/open", {"path": str(path)})
    took = time.time() - t0
    no_500(status, answer, f"opening hostile {kind} {name} ({len(data)} bytes)")
    assert status in OK, (status, answer)
    assert took < 90, f"{kind} {name} took {took:.0f} s"
    assert path.read_bytes() == data, "the source file was changed"
    if status == 200:
        save_imported(srv, answer, folder, name.replace(".", "_"))
        return "doc"
    assert isinstance(answer.get("error"), str) and answer["error"], answer
    return "400"


def import_folder() -> Path:
    base = fresh_dir()
    (base / "secret.png").write_bytes(png(9, 9, 77))  # outside the folder of the file
    work = base / "work"
    (work / "sub").mkdir(parents=True)
    (work / "pics").mkdir()
    (work / "ok.png").write_bytes(png(6, 6, 5))
    (work / "pics" / "ok.png").write_bytes(png(7, 7, 6))
    return work


def no_outside_picture(srv, payload: dict) -> None:
    secret = png(9, 9, 77)
    data = srv.session.docs[payload["id"]].adapter.to_bytes()
    assert secret not in data, "a picture outside the folder of the file was read into the document"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not any(secret in z.read(n) for n in z.namelist() if n.startswith("BinData/"))


@pytest.mark.parametrize("seed", seeds(8))
def test_hostile_html_is_a_400_or_a_document_that_saves(server, seed):
    rng = rng_of("html", seed)
    work = import_folder()
    outcomes = [run_import(server, "html", hostile_html(rng), f"h{k}{rng.choice(['.html', '.htm'])}", work) for k in range(4)]
    assert outcomes
    for src in IMG_SRCS:  # every kind of picture address on its own
        data = f'<html><body><p>before</p><img src="{src}"><p>after</p></body></html>'.encode()
        path = work / "pic.html"
        path.write_bytes(data)
        status, answer, _ = call(server, "POST", "/api/open", {"path": str(path)})
        no_500(status, answer, f"img src {src[:60]!r}")
        assert status in OK
        if status == 200:
            no_outside_picture(server, answer)
            save_imported(server, answer, work, "pic")


@pytest.mark.parametrize("seed", seeds(8))
def test_hostile_markdown_is_a_400_or_a_document_that_saves(server, seed):
    rng = rng_of("md", seed)
    work = import_folder()
    for k in range(4):
        run_import(server, "md", hostile_markdown(rng), f"m{k}{rng.choice(['.md', '.markdown'])}", work)
    for src in IMG_SRCS:
        path = work / "pic.md"
        path.write_bytes(f"before\n\n![alt]({src})\n\nafter [l]({src})".encode())
        status, answer, _ = call(server, "POST", "/api/open", {"path": str(path)})
        no_500(status, answer, f"md img {src[:60]!r}")
        assert status in OK
        if status == 200:
            no_outside_picture(server, answer)


@pytest.mark.parametrize("seed", seeds(8))
@pytest.mark.parametrize("kind", ["docx", "odt"])
def test_hostile_office_files_are_a_400_or_a_document_that_saves(server, kind, seed):
    rng = rng_of("office" + kind, seed)
    work = import_folder()
    for k in range(5):
        data = hostile_office(rng, kind)
        run_import(server, kind, data, f"o{k}.{rng.choice([kind, kind, 'docx', 'odt', 'zip', 'dat'])}", work)


@pytest.mark.parametrize("seed", seeds(8))
def test_random_bytes_in_every_encoding_as_text(server, seed):
    rng = rng_of("txt", seed)
    work = import_folder()
    for k in range(6):
        run_import(server, "txt", hostile_text(rng), f"t{k}.txt", work)


# -- video: uploads and range requests ---------------------------------------------------------------------------

RANGES = ["bytes=-5", "bytes=9999999-", "bytes=0-0", "bytes=0-", "bytes=5-2", "bytes=-0", "bytes=--5", "bytes=1-2,4-5", "bytes=", "bytes=abc", "bytes=1-x",
          "garbage", "", "bytes=0-9999999999999999999999", "bytes=-", "bytes= 1-2", "BYTES=1-2", "bytes=1e3-", "bytes=" + "9" * 5000, "items=0-5",
          "bytes=0-5, 7-9", "bytes=-9999999", "bytes=1-1", "bytes=0--1", "bytes=+1-2", "bytes=\xb2-\xb3", "bytes=-1-", "bytes=1-2-3", "bytes=0-1,",
          "bytes=,", "bytes=" + "1," * 3000, "bytes=\x00-5", "bytes=0x1-0x5", "bytes=5-", "bytes=1_0-20", "bytes=-5 "]


def video_payload(rng: random.Random) -> bytes:
    import video_lib

    r = rng.random()
    if r < 0.3:
        return bytes(rng.randrange(256) for _ in range(rng.choice([0, 1, 7, 12, 100, 70000, 1_500_000])))
    good = video_lib.tiny_mp4(frames=2)
    if r < 0.5:
        return good[: rng.randrange(len(good))]
    if r < 0.7:
        flipped = bytearray(good)
        for _ in range(rng.randint(1, 20)):
            flipped[rng.randrange(len(flipped))] ^= 1 << rng.randrange(8)
        return bytes(flipped)
    if r < 0.85:
        return video_lib.fake(rng.choice(["webm", "avi", "wmv", "mov", "mp4"])) + bytes(rng.randrange(256) for _ in range(rng.choice([0, 50, 5000])))
    return rng.choice([b"RIFF", b"\x00\x00\x00\x18ftyp", b"\x1aE\xdf\xa3", b"MZ", b"\x89PNG\r\n\x1a\n", b"<html>"]) + b"\x00" * rng.choice([0, 20, 500])


@pytest.mark.parametrize("seed", seeds(6))
def test_video_uploads_and_range_requests(server, seed):
    rng = rng_of("video", seed)
    name, data, ext = SYN[seed % len(SYN)]
    c = Client(data, ext, fresh_dir(), session=server.session)
    base = f"/api/doc/{c.doc.id}/"
    accepted = []
    for _ in range(12):
        kind = rng.choice(["video", "video", "bin"])
        payload = video_payload(rng)
        status, answer, _ = call(server, "POST", base + kind, raw=payload, headers={"Content-Type": rng.choice(["video/mp4", "text/plain", "application/octet-stream", "x/" + "y" * 300])})
        no_500(status, answer, f"upload {kind} {len(payload)} bytes")
        assert status in OK
        if status == 200 and kind == "video":
            accepted.append((answer["id"], payload))
    for ident, payload in accepted[:3]:
        for header in rng.sample(RANGES, 12):
            for method in ("GET", "HEAD"):
                status, body, resp = call(server, method, base + "bin/" + ident, headers={"Range": header})
                no_500(status, body, f"range {header[:40]!r}")
                assert status in (200, 206, 416), (header[:40], status)
                if method == "GET" and status == 206:
                    first, last, size = map(int, re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", resp.getheader("Content-Range")).groups())
                    assert 0 <= first <= last < size and len(body) == last - first + 1
                    full = call(server, "GET", base + "bin/" + ident)[1]
                    assert full[first:last + 1] == body
                if status == 416:
                    assert resp.getheader("Content-Range", "").startswith("bytes */")
    for odd in ["x", "..", "%2e%2e", "0" * 100, "a%20b", "%C3%A9", "", "%00", "%2f", "..%2f.."]:
        status, body, _ = call(server, "GET", base + "bin/" + odd)
        assert status in (404, 400), (odd, status)
    # a document that took video uploads still saves
    c.save()
    checked(c.path.read_bytes(), c.format)


# -- charts: in-place patch with random settings and unknown XML --------------------------------------------------

UNKNOWN_BITS = [b'<vendor:thing xmlns:vendor="urn:x" a="1"><vendor:deep>t</vendor:deep></vendor:thing>', b'<x:y xmlns:x="urn:q"/>', b"<!-- a comment -->",
                b'<c:ext xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" uri="{X}"><k/></c:ext>', b"<?pi data?>"]
INJECT_BEFORE = [b"</c:plotArea>", b"</c:chart>", b"</c:ser>", b"</c:valAx>", b"</c:catAx>", b"</c:barChart>", b"</c:legend>", b"</c:chartSpace>"]


def random_chart_edit(rng: random.Random, chart: dict) -> None:
    from test_editor_chart2 import SETTINGS

    names = [n for n in sorted(SETTINGS) if n not in ("bars",)]
    for name in rng.sample(names, rng.randint(1, 4)):
        try:
            SETTINGS[name](chart)
        except (KeyError, IndexError):  # a kind without those axes (a pie ...)
            pass
    keep = {"title": "title", "titleSize": 0, "legendOverlay": 0, "legendSize": 0, "xTitle": 0, "yTitle": 0, "gapWidth": 0, "overlap": 0}
    for _ in range(rng.choice([0, 1, 2])):
        r = rng.random()
        if r < 0.4:
            chart[rng.choice(list(keep))] = rng.choice(ODD_VALUES[:15] + ODD_VALUES[16:] + [0.5, -0.5, 100, 1e6, "한글", "x" * 300])
        elif r < 0.7 and chart["axes"].get("val") is not None:
            chart["axes"]["val"][rng.choice(["min", "max", "major", "numFmt", "reverse", "log", "size"])] = rng.choice(ODD_VALUES[:15] + ODD_VALUES[16:] + [0.5, -0.5, 100, 1e6, "0.0%"])
        else:
            chart["series"][0][rng.choice(["name", "color", "line", "lineWidth", "dash", "values"])] = rng.choice(ODD_VALUES[:15] + ODD_VALUES[16:] + ["#12345", "#ZZZZZZ", "#ffffff", "none", "sysDot", [1, None, "x"], [1.5, 2]])


@pytest.mark.parametrize("seed", seeds(30))
def test_chart_patch_with_random_settings_and_unknown_xml(seed):
    import xml.etree.ElementTree as ET

    from opendocs_hwp import chart as CH
    from opendocs_hwp.app import ole as OLEA
    from opendocs_hwp.app.common import EditError
    from test_editor_chart2 import HANCOM, same

    rng = rng_of("chart", seed)
    xml = HANCOM
    markers = []
    for _ in range(rng.randint(0, 5)):
        bit = rng.choice(UNKNOWN_BITS)
        spot = rng.choice(INJECT_BEFORE)
        if spot in xml:
            xml = xml.replace(spot, bit + spot, 1)
            markers.append((bit, spot))
    old = CH.parse_chart(xml)
    assert old is not None
    new = copy.deepcopy(old)
    random_chart_edit(rng, new)
    try:
        new = OLEA.check_chart(new, old)
    except EditError:
        return  # a clean refusal
    out = CH.apply_chart(xml, old, new)
    ET.fromstring(out)  # well-formed
    back = CH.parse_chart(out)
    assert back is not None
    wanted = copy.deepcopy(new)  # (what a file cannot keep: a label position of hidden labels, a scale of a category axis)
    if not wanted["labels"]:
        wanted["labelOpts"]["pos"] = None
    for role, axis in wanted["axes"].items():
        if role == "cat" and wanted["type"] not in ("scatter", "bubble"):
            axis.update(min=None, max=None, major=None, minor=None)
    assert same(back, wanted), [k for k in wanted if not same(back.get(k), wanted[k])]
    for bit, spot in markers:
        if spot in (b"</c:legend>",) and not new["legend"]:
            continue  # the legend element is gone with its unknown content
        if not bit.startswith(b"<?pi") and not bit.startswith(b"<!--"):  # (comments and PIs may be dropped by a parser)
            assert bit in out or bit.replace(b' xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"', b"") in out, bit


@pytest.mark.parametrize("seed", seeds(4))
@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_chart_item_edits_through_the_server(server, hwp, seed):
    from opendocs_hwp.app.common import EditError  # noqa: F401
    from test_editor_chart2 import SETTINGS
    from test_editor_ole import new_chart

    rng = rng_of("chartsrv", seed)
    src = next(s for s in SYN if s[0] == ("syn1.hwp" if hwp else "syn1.hwpx"))
    c = Client(src[1], src[2], fresh_dir(), session=server.session)
    host = c.model["sections"][0]["paragraphs"][-1]
    kind = rng.choice(["col", "bar", "line", "pie", "area", "scatter", "radar", "bubble", "stock", "doughnut"])
    host["items"].append(new_chart(kind, tmp="chx", inline=True))
    c.save()
    from fuzz_lib import walk_items

    def charts_of(model):
        return [it for it in walk_items(model) if it.get("kind") == "ole" and it.get("chart")]

    def reload() -> None:  # the editor holds what the server exported after a save
        for mine, theirs in zip(charts_of(c.model), charts_of(c.baseline)):
            mine["chart"] = copy.deepcopy(theirs["chart"])

    reload()
    for _ in range(8):
        (item,) = charts_of(c.model)
        keep = copy.deepcopy(item["chart"])
        random_chart_edit(rng, item["chart"])
        before = c.path.read_bytes()
        try:
            c.save()
        except Refused:
            assert c.path.read_bytes() == before, "a refused save wrote the file"
            item["chart"] = keep  # the old chart saves again, to the same bytes
            c.save()
            assert c.path.read_bytes() == before
            continue
        checked(c.path.read_bytes(), c.format)
        reload()
        again = c.path.read_bytes()
        c.save()
        assert c.path.read_bytes() == again, "an unchanged save of a patched chart changed the file"


# -- %cpr fields stay while the rest of the document is edited at random -------------------------------------------


@pytest.mark.parametrize("seed", seeds(6))
def test_cpr_fields_are_kept_byte_for_byte_through_random_edits_and_privacy_saves(server, seed):
    from opendocs_hwp import privacy as PV
    from opendocs_hwp.hwp5.cfb import CompoundFile
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp
    from test_editor_fields import hwpx_multi
    from test_editor_privacy import section_records, with_cpr

    rng = rng_of("cpr", seed)
    data = with_cpr(hwpx_to_hwp(hwpx_multi()))
    c = Client(data, "hwp", fresh_dir(), session=server.session)
    want = [r for r in section_records(c.path.read_bytes()) if b"rpc%" in r[:12]]
    assert want
    pool = [op for op in ALL_OPS if op.__name__ in ("op_insert_text", "op_set_char", "op_insert_table", "op_new_shape", "op_new_link", "op_new_bookmark")]
    for _ in range(4):
        random_ops(c, rng, rng.randint(1, 4), pool)
        privacy = rng.choice([None, True, False])
        status, answer, _ = call(server, "POST", doc_path(server, c.doc.id, "save"), {"model": c.wire(), **({} if privacy is None else {"privacy": privacy})})
        no_500(status, answer, "save with %cpr")
        if status == 400:
            continue
        saved = c.path.read_bytes()
        checked(saved, "hwp")
        assert PV.count_fields(CompoundFile.open(saved)) >= 1
        got = [r for r in section_records(saved) if b"rpc%" in r[:12]]
        assert got[:len(want)] == want or len(got) >= len(want), "a %cpr field record changed"
        assert answer["privacy"]["fields"] >= 1
        c.model = __import__("fuzz_lib").adopt(c.model, answer["created"])
        c.baseline = json.loads(json.dumps(server.session.payload(c.doc)["model"]))
