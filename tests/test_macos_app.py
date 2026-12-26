"""The Mac app (macos/): the editor server it starts goes when the app goes (OPENDOCS_HWP_EXIT_WITH_PARENT), and,
with OPENDOCS_HWP_MAC_APP=1 on a Mac with the Swift compiler, the app is built (macos/build.sh --release into a temporary
folder), checked (both architectures, signature, Info.plist, the bundled package) and run: it opens a document, keeps
the window's title and unsaved mark in step with the page and prints to a PDF without any panel."""

from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument

ROOT = Path(__file__).resolve().parents[1]

PARENT = r"""
import os, subprocess, sys, time
log = sys.argv[1]
env = dict(os.environ)
if sys.argv[2] == "1":
    env["OPENDOCS_HWP_EXIT_WITH_PARENT"] = "1"
else:
    env.pop("OPENDOCS_HWP_EXIT_WITH_PARENT", None)
with open(log, "w") as out:
    child = subprocess.Popen([sys.executable, "-u", "-m", "opendocs_hwp", "edit", "--no-browser", "--port", "0"],
                             stdout=out, stderr=subprocess.STDOUT, env=env, start_new_session=True)
for _ in range(200):
    if "http://127.0.0.1:" in open(log).read():
        break
    time.sleep(0.05)
print(child.pid, flush=True)
"""  # the parent goes at once without waiting for the child


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a child of ours that has ended but not been waited for (not the case here: the parent is gone) counts as gone
    try:
        out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return True
    return bool(out) and not out.startswith("Z")


def start(tmp_path, flag: str) -> int:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), OPENDOCS_HWP_LOCAL_FONTS="0")
    res = subprocess.run([sys.executable, "-c", PARENT, str(tmp_path / f"server{flag}.log"), flag],
                         capture_output=True, text=True, env=env, timeout=60)
    assert res.returncode == 0, res.stderr
    assert "http://127.0.0.1:" in (tmp_path / f"server{flag}.log").read_text()
    return int(res.stdout.split()[0])


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX parent processes")
def test_the_editor_server_goes_when_the_app_goes(tmp_path):
    watched, plain = start(tmp_path, "1"), start(tmp_path, "0")
    try:
        deadline = time.time() + 10
        while alive(watched) and time.time() < deadline:
            time.sleep(0.2)
        assert not alive(watched)
        assert alive(plain)  # without the setting a server outlives whoever started it (the command line's way)
    finally:
        for pid in (watched, plain):
            try:
                os.kill(pid, 9)
            except OSError:
                pass


def test_decomposed_hangul_names_open_under_the_composed_name(tmp_path):
    from opendocs_hwp.app.server import Session, composed

    doc = HwpxDocument()
    doc.add_paragraph("이름")
    nfc = tmp_path / unicodedata.normalize("NFC", "한글 이름.hwpx")
    doc.save(nfc)
    nfd = Path(unicodedata.normalize("NFD", str(nfc)))
    if not nfd.exists():
        assert composed(nfd) == nfd  # a file system that tells the forms apart: nothing to do
        pytest.skip("this file system keeps NFC and NFD names apart")
    session = Session()
    opened = session.open(str(nfd))
    assert opened.name == "한글 이름.hwpx" and str(opened.path) == str(nfc)
    assert session.open(str(nfc)) is opened  # already open under the other form
    assert composed(tmp_path / "missing 한글.hwpx") == tmp_path / "missing 한글.hwpx"


# -- the app itself ----------------------------------------------------------------------------------------------------

mac_app = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("OPENDOCS_HWP_MAC_APP") != "1" or not shutil.which("swiftc"),
    reason="the Mac app is built and run only on a Mac with Swift, when OPENDOCS_HWP_MAC_APP=1")

APP = "OpenDocs HWP.app"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    dist = tmp_path_factory.mktemp("dist")
    res = subprocess.run([str(ROOT / "macos" / "build.sh"), "--release"], capture_output=True, text=True,
                         env=dict(os.environ, ODH_APP_DIST=str(dist)), timeout=900)
    assert res.returncode == 0, res.stdout + res.stderr
    return dist / APP


@mac_app
def test_the_bundle(built):
    contents = built / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "local.opendocs-hwp.editor"
    assert info["CFBundleExecutable"] == "OpenDocs HWP"
    assert info["NSAppTransportSecurity"]["NSAllowsLocalNetworking"] is True
    handled = {u for t in info["CFBundleDocumentTypes"] for u in t["LSItemContentTypes"]}
    declared = {d["UTTypeIdentifier"]: d["UTTypeTagSpecification"]["public.filename-extension"]
                for d in info["UTImportedTypeDeclarations"]}
    assert declared == {"local.opendocs-hwp.editor.hwp": ["hwp"], "local.opendocs-hwp.editor.hwpx": ["hwpx"]}
    assert set(declared) <= handled  # and 한컴 뷰어's own types, where it is installed
    assert {t["LSHandlerRank"] for t in info["CFBundleDocumentTypes"]} == {"Alternate"}
    assert "공개 문서를 참고하여 개발하였습니다" in info["NSHumanReadableCopyright"]
    archs = subprocess.run(["lipo", "-archs", str(contents / "MacOS" / "OpenDocs HWP")], capture_output=True, text=True)
    assert set(archs.stdout.split()) == {"x86_64", "arm64"}
    assert subprocess.run(["codesign", "--verify", "--deep", str(built)], capture_output=True).returncode == 0
    res = contents / "Resources"
    assert (res / "python" / "opendocs_hwp" / "app" / "static" / "js" / "host.js").is_file()
    assert not list((res / "python").rglob("__pycache__"))
    runtime = res / "runtime"  # the Python of a released app
    assert (runtime / "lib" / "python3.14" / "LICENSE.txt").is_file()
    programs = [runtime / "bin" / "python3", *runtime.rglob("*.so")]
    assert len(programs) > 20
    for program in programs:  # none for one kind of Mac only: macOS warns about an app with Intel parts
        archs = subprocess.run(["lipo", "-archs", str(program)], capture_output=True, text=True).stdout
        assert set(archs.split()) == {"x86_64", "arm64"}, program
    assert (built.parent / "OpenDocs-HWP-Mac.zip").is_file()
    assert (res / "LICENSE").is_file() and (res / "NOTICE").is_file() and (res / "AppIcon.icns").is_file()


@mac_app
def test_the_app_opens_a_document_and_prints_it_to_pdf(built, tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("맥 앱 시험")
    doc.add_paragraph("둘째 쪽", page_break=True)
    path = tmp_path / "맥 앱 시험.hwpx"
    doc.save(path)
    steps = [
        {"js": "return {name: tabsUi.active.info.name, pages: editor.layout.pages.length, title: document.title};"},
        {"js": "editor.setSel({list: 's0', para: 0, off: 0}); editor.insertText('가'); "
               "await new Promise(r => setTimeout(r, 400)); return tabsUi.anyDirty();"},
        {"js": "const t0 = Date.now(); await window.printApi.printDocument({}); "
               "return {printRoot: !!document.getElementById('print-root'), ms: Date.now() - t0};"},
    ]
    script, out, pdf = tmp_path / "steps.json", tmp_path / "out.json", tmp_path / "print.pdf"
    script.write_text(json.dumps(steps))
    env = {"ODH_TEST_SCRIPT": str(script), "ODH_TEST_OUT": str(out), "ODH_TEST_QUIT": "1", "ODH_PRINT_TO_PDF": str(pdf)}
    cmd = ["open", "-n", "-W", "-a", str(built)]
    for k, v in env.items():
        cmd += ["--env", f"{k}={v}"]
    subprocess.run(cmd + [str(path)], timeout=180, check=True)
    answer = json.loads(out.read_text())
    opened, dirty, printed = answer["results"]
    assert opened["name"] == "맥 앱 시험.hwpx" and opened["pages"] == 2  # composed Hangul, not Finder's decomposed
    assert dirty is True and answer["edited"] is True  # the window's unsaved mark
    assert answer["windowTitle"] == "맥 앱 시험.hwpx"
    assert os.path.samefile(answer["representedFile"], path)  # (a file URL's path comes back decomposed)
    assert printed["printRoot"] is False
    data = pdf.read_bytes()
    assert data.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page[^s]", data)) == 2
    assert re.search(rb"/MediaBox\s*\[0 0 595 842\]", data)  # A4
    # running it wrote nothing into the app: its signature still holds (Gatekeeper refuses an app whose files changed)
    assert subprocess.run(["codesign", "--verify", "--strict", str(built)], capture_output=True).returncode == 0
