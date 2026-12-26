"""`opendocs-hwp app` (app/desktop.py): the editor in a window of its own. A script stands in for the browser
(fake_browser.py), so these run without one, on Windows too."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import desktop
from opendocs_hwp.app.autosave import cache_root
from opendocs_hwp.app.server import PORTS, make_server

HERE = Path(__file__).resolve().parent


#: Runs `opendocs-hwp app` with fake_browser.py in the browser's place. (Not a .cmd file named by OPENDOCS_HWP_BROWSER:
#: cmd.exe would cut the address at its "&".)
APP = """
import subprocess, sys
real, fake, log = subprocess.Popen, sys.argv[1], sys.argv[2]
subprocess.Popen = lambda command, **kw: real([sys.executable, fake, log, *command[1:]], **kw)
from opendocs_hwp.__main__ import main
sys.exit(main(["app", *sys.argv[3:]]))
"""


@pytest.fixture()
def log(tmp_path, monkeypatch):
    """The log of the stand-in browser (one JSON line per window)."""
    monkeypatch.setenv("OPENDOCS_HWP_BROWSER", "browser")
    return tmp_path / "browser.log"


def lines(log: Path, count: int) -> list[dict]:
    deadline = time.time() + 60
    while time.time() < deadline:
        if log.exists() and len(found := log.read_text(encoding="utf-8").splitlines()) >= count:
            return [json.loads(x) for x in found]
        time.sleep(0.05)
    raise AssertionError(f"{count} window(s) expected; {log.read_text(encoding='utf-8') if log.exists() else 'none'}")


def start(log: Path, *args: str) -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=str(HERE.parent / "src"), PYTHONIOENCODING="utf-8")
    return subprocess.Popen([sys.executable, "-c", APP, str(HERE / "fake_browser.py"), str(log), *args], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def document(path: Path, text: str) -> Path:
    doc = HwpxDocument()
    doc.add_paragraph(text)
    doc.save(path)
    return path


def test_the_server_lives_as_long_as_its_windows_and_a_second_file_joins_it(log, tmp_path):
    first = start(log, str(document(tmp_path / "첫 문서.hwpx", "가")))
    try:
        one = lines(log, 1)[0]
        assert one["status"] == 200 and one["page"] and one["socket"].startswith("HTTP/1.1 101")
        assert [d["name"] for d in one["docs"]] == ["첫 문서.hwpx"]
        assert "&w=1#doc=" in one["url"] and any(a.startswith("--user-data-dir=") for a in one["args"])
        assert json.loads((cache_root() / "window.json").read_text(encoding="utf-8"))["pid"]

        second = start(log, str(document(tmp_path / "둘째 문서.hwpx", "나")))
        two = lines(log, 2)[1]
        assert second.wait(30) == 0  # it handed the file over and went
        assert [d["name"] for d in two["docs"]] == ["첫 문서.hwpx", "둘째 문서.hwpx"]
        assert two["url"].split("/?")[0] == one["url"].split("/?")[0]
        assert first.poll() is None

        Path(str(log) + ".close").write_text("")
        assert first.wait(30) == 0
        assert not (cache_root() / "window.json").exists()
    finally:
        Path(str(log) + ".close").write_text("")
        first.kill()


def test_a_file_that_cannot_be_opened_is_told_and_nothing_stays_running(log, tmp_path):
    bad = tmp_path / "깨진 문서.hwp"
    bad.write_bytes(b"not a document")
    process = start(log, str(bad))
    out = process.communicate(timeout=60)[0]
    assert process.returncode == 1 and out
    assert not log.exists() and not (cache_root() / "window.json").exists()


def test_a_record_of_an_editor_that_is_gone_is_not_followed():
    cache_root().mkdir(parents=True, exist_ok=True)
    for text in ("", "[]", "{}", json.dumps({"port": 1, "token": "x", "pid": 1})):
        (cache_root() / "window.json").write_text(text, encoding="utf-8")
        assert desktop.running() is None


def test_the_address_stays_the_same_from_one_start_to_the_next():
    """What the page keeps in the browser (환경 설정, 단축키, 매크로 ...) belongs to the address, port included."""
    first = make_server()
    port = first.server_address[1]
    try:
        assert port in PORTS or all(_taken(p) for p in PORTS)
        other = make_server()  # another editor at the same time
        assert other.server_address[1] != port
        other.server_close()
    finally:
        first.server_close()
    again = make_server()
    assert again.server_address[1] == port
    again.server_close()


def _taken(port: int) -> bool:
    import socket

    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False
