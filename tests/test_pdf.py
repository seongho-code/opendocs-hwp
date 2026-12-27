"""PDF로 저장 without a browser: the command line of the headless browser, its time limit and clean-up (a small script
stands in for the browser and speaks the DevTools pipe), the messages when there is none, and the server's endpoint."""

from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument, __main__ as cli
from opendocs_hwp.app import headless, server as S
from opendocs_hwp.pdf import NO_BROWSER, PdfError, print_options, to_pdf

posix = pytest.mark.skipif(os.name == "nt", reason="the stand-in browser is a script with a #! line")

# reads the pipe like a browser does; MODE: ok (answers), silent, dies; it leaves a child behind like renderers
FAKE = """#!{python}
import json, os, subprocess, sys, time
MODE, LOG = {mode!r}, {log!r}
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
profile = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--user-data-dir="))
json.dump({{"argv": sys.argv, "pid": os.getpid(), "child": child.pid, "profile": profile}}, open(LOG, "w"))
if MODE == "dies":
    print("no sandbox for you", file=sys.stderr)
    sys.exit(3)
buf = b""
while True:
    chunk = os.read(3, 65536)
    if not chunk:
        break
    buf += chunk
    while b"\\0" in buf:
        raw, buf = buf.split(b"\\0", 1)
        msg = json.loads(raw)
        if MODE == "silent":
            continue
        result = {{"Target.createTarget": {{"targetId": "T"}}, "Target.attachToTarget": {{"sessionId": "S"}}}}.get(msg["method"], {{}})
        os.write(4, json.dumps({{"id": msg["id"], "result": result}}).encode() + b"\\0")
        if msg["method"] == "Browser.close":
            sys.exit(0)
"""


def fake(tmp_path: Path, mode: str) -> tuple[str, Path]:
    path, log = tmp_path / f"browser-{mode}", tmp_path / f"{mode}.json"
    path.write_text(FAKE.format(python=sys.executable, mode=mode, log=str(log)))
    path.chmod(0o755)
    return str(path), log


def gone(pid: int) -> bool:
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:
            os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            pass
        time.sleep(0.05)
    return False


def test_the_command_line_has_a_pipe_a_profile_and_no_address(tmp_path):
    args = headless.command("/x/chrome", str(tmp_path))
    assert "--headless=new" in args and "--remote-debugging-pipe" in args and f"--user-data-dir={tmp_path}" in args
    assert not any("remote-debugging-port" in a or "http" in a or "token" in a for a in args)
    assert args[-1] == "about:blank"


@posix
def test_a_browser_that_answers_is_closed_with_its_children_and_profile(tmp_path):
    exe, log = fake(tmp_path, "ok")
    with headless.Headless(exe, timeout=30) as page:
        assert page.session == "S"
    seen = json.loads(log.read_text())
    assert gone(seen["pid"]) and gone(seen["child"])
    assert not os.path.exists(seen["profile"])


@posix
def test_time_limit_kills_the_browser_and_removes_the_profile(tmp_path):
    exe, log = fake(tmp_path, "silent")
    start = time.monotonic()
    with pytest.raises(headless.BrowserError, match="answer"):
        headless.Headless(exe, timeout=1.5)
    assert time.monotonic() - start < 15
    seen = json.loads(log.read_text())
    assert gone(seen["pid"]) and gone(seen["child"])
    assert not os.path.exists(seen["profile"])


@posix
def test_a_browser_that_ends_is_reported_with_its_last_words(tmp_path):
    exe, log = fake(tmp_path, "dies")
    with pytest.raises(headless.BrowserError, match="no sandbox for you"):
        headless.Headless(exe, timeout=20)
    assert not os.path.exists(json.loads(log.read_text())["profile"])


def test_a_browser_that_is_not_there(tmp_path):
    with pytest.raises(headless.BrowserError, match="not found"):
        headless.Headless(str(tmp_path / "nothing"))


def make(tmp_path: Path) -> Path:
    doc = HwpxDocument()
    doc.add_paragraph("본문")
    doc.save(tmp_path / "a.hwpx")
    return tmp_path / "a.hwpx"


def test_options_and_refusals(tmp_path, monkeypatch):
    assert print_options(pages="1-3", nup=2)["range"] == "pages"
    assert print_options()["copies"] == 1
    with pytest.raises(PdfError):
        print_options(nup=3)
    source = make(tmp_path)
    with pytest.raises(PdfError, match="another file"):
        to_pdf(source, source)
    monkeypatch.setattr("opendocs_hwp.pdf.find_browser", lambda: None)
    with pytest.raises(PdfError) as info:
        to_pdf(source, tmp_path / "a.pdf")
    assert str(info.value) == NO_BROWSER and not (tmp_path / "a.pdf").exists()
    with pytest.raises(PdfError, match="not found"):
        to_pdf(source, tmp_path / "a.pdf", browser=str(tmp_path / "nothing"))


def test_command_line_messages_and_exit_codes(tmp_path, monkeypatch, capsys):
    source = make(tmp_path)
    monkeypatch.setattr("opendocs_hwp.pdf.find_browser", lambda: None)
    assert cli.main(["convert", str(source), str(tmp_path / "a.pdf")]) == 1
    err = capsys.readouterr().err
    assert "브라우저" in err and "OPENDOCS_HWP_BROWSER" in err
    assert cli.main(["convert", str(source), str(tmp_path / "a.pdf"), "--browser", str(tmp_path / "no")]) == 1
    assert cli.main(["convert", str(source), str(tmp_path / "a.pdf"), "--option", "speed=1"]) == 1
    assert cli.main(["convert", str(source), str(tmp_path / "a.pdf"), "--option", "memos=maybe"]) == 1
    assert cli.main(["convert", str(source), str(tmp_path / "a.hwp"), "--browser", "x"]) == 1
    assert cli.main(["convert", str(source), str(tmp_path / "a.pdf"), "--distribution"]) == 1
    assert not (tmp_path / "a.pdf").exists()


# -- the server ----------------------------------------------------------------------------------------------------


@pytest.fixture()
def running(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENDOCS_HWP_LOCAL_FONTS", "0")
    srv = S.EditorServer(0)
    srv.session.store.root = tmp_path / "state"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    doc = srv.session.open(str(make(tmp_path)))
    yield srv, doc
    srv.shutdown()
    srv.server_close()


def call(srv, method, path, body=None, token=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
    headers = {"X-OpenDocs-Token": srv.session.token if token is None else token}
    if host:
        headers["Host"] = host
    conn.request(method, path, None if body is None else json.dumps(body), headers)
    res = conn.getresponse()
    data = res.read()
    conn.close()
    return res, data


def body(tmp_path, **over):
    return {"path": str(tmp_path / "out.pdf"), "root": '<div id="print-root"><div class="print-page">x</div></div>',
            "css": "@page { size: 210mm 297mm }", "fonts": "", "title": "</title><script>x", **over}


def test_endpoint_writes_what_the_renderer_returns(running, tmp_path, monkeypatch):
    srv, doc = running
    pages = []
    monkeypatch.setattr(srv, "print_pdf", lambda page: pages.append(page) or b"%PDF-1.4 fake")
    res, data = call(srv, "POST", f"/api/doc/{doc.id}/pdf", body(tmp_path))
    assert res.status == 200, data
    assert (tmp_path / "out.pdf").read_bytes() == b"%PDF-1.4 fake"
    html = pages[0].decode()
    assert "&lt;/title&gt;&lt;script&gt;x" in html and 'href="/style.css"' in html and "print-root" in html


def test_endpoint_refuses(running, tmp_path, monkeypatch):
    srv, doc = running
    monkeypatch.setattr(S, "find_browser", lambda: None)
    url = f"/api/doc/{doc.id}/pdf"
    res, data = call(srv, "POST", url, body(tmp_path))
    assert res.status == 501 and json.loads(data)["code"] == "no-browser"
    for bad in ({"path": str(tmp_path / "x.txt")}, {"path": str(tmp_path / "none" / "x.pdf")}, {"root": ""}, {"css": 1}):
        assert call(srv, "POST", url, body(tmp_path, **bad))[0].status == 400, bad
    assert call(srv, "POST", url, body(tmp_path), token="wrong")[0].status == 403
    assert call(srv, "POST", url, body(tmp_path), host="evil.example")[0].status == 403
    assert call(srv, "GET", "/api/print-job/abc", token="wrong")[0].status == 403
    assert call(srv, "GET", "/api/print-job/abc")[0].status == 404
    assert not (tmp_path / "out.pdf").exists()


def test_the_print_page_is_served_without_script(running):
    srv, _ = running
    srv.print_jobs["k"] = S.print_page(root="<div></div>", css="", fonts="", title="t")
    res, data = call(srv, "GET", "/api/print-job/k")
    assert res.status == 200 and "default-src 'none'" in res.getheader("Content-Security-Policy")
    assert b"<title>t</title>" in data
