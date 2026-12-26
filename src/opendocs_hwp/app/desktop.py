"""The editor in a window of its own (``opendocs-hwp app [FILE]``): what the Windows program and its shortcuts run.

The window belongs to a Chromium browser that is on the computer (Edge on every Windows 10/11, else Chrome, Whale,
Brave, Chromium) started in its application mode: no address bar and no tabs, a profile of its own (in the editor's
cache folder), so nothing is shared with the person's own browsing. Without such a browser the page opens in the
default one.

- The server goes when its last window is closed. The page holds a WebSocket open to it (``GET /api/window``,
  js/window.js) for as long as the window lives; watching the browser's process alone would not do, because a browser
  that is already running takes the new window over and the process started here ends at once.
- A file opened while the editor runs (a double click in the Explorer) goes to that server as another window:
  ``window.json`` in the cache folder tells where it listens.
- ``pythonw.exe`` has no console: messages go to ``window.log`` in the cache folder, and what stops the start is shown
  in a message box.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .autosave import _private_dir, _write_private, cache_root

TITLE = "OpenDocs HWP"
GRACE = 5.0            # seconds without a window (and without the browser's process) before the server goes
GRACE_RUNNING = 60.0   # the same while the browser's process is still there (a crashed page that is being reloaded)
START_WAIT = 20.0      # seconds for the window to show before the default browser is tried
START_LIMIT = 180.0    # seconds without any window at all before giving up

#: Windows: names under "App Paths" in the registry, and the usual places below the program folders.
_WINDOWS = (
    ("msedge.exe", r"Microsoft\Edge\Application\msedge.exe"),
    ("chrome.exe", r"Google\Chrome\Application\chrome.exe"),
    ("whale.exe", r"Naver\Naver Whale\Application\whale.exe"),
    ("brave.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
)
_MAC = ("Google Chrome", "Microsoft Edge", "Whale", "Brave Browser", "Chromium")
_LINUX = ("google-chrome", "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable", "naver-whale-stable",
          "brave-browser", "chromium", "chromium-browser")


def _registered(exe: str) -> str | None:
    """The path registered for a program under "App Paths" (Windows only)."""
    import winreg

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                return str(winreg.QueryValueEx(key, None)[0]).strip('"')
        except OSError:
            continue
    return None


def find_browser() -> str | None:
    """A Chromium browser that has an application mode, or None. OPENDOCS_HWP_BROWSER names another one."""
    override = os.environ.get("OPENDOCS_HWP_BROWSER")
    if override:
        return override
    if os.name == "nt":
        bases = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        for exe, below in _WINDOWS:
            for path in [_registered(exe)] + [os.path.join(b, below) for b in bases if b]:
                if path and os.path.isfile(path):
                    return path
        return None
    if sys.platform == "darwin":
        for name in _MAC:
            for apps in (Path("/Applications"), Path.home() / "Applications"):
                path = apps / f"{name}.app" / "Contents" / "MacOS" / name
                if path.is_file():
                    return str(path)
        return None
    return next((p for p in map(shutil.which, _LINUX) if p), None)


def open_window(browser: str, url: str) -> subprocess.Popen | None:
    """Start `browser` with one application window that shows `url`; None when it cannot be started."""
    profile = cache_root() / "window" / Path(browser).stem.lower().replace(" ", "-")
    first = not profile.exists()
    _private_dir(profile)
    command = [browser, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
               "--disable-background-mode", "--disable-features=Translate"]
    if first:  # later the browser itself remembers the window's size and place
        command.append("--window-size=1360,900")
    try:
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError as exc:
        print(f"cannot start {browser}: {exc}", file=sys.stderr, flush=True)
        return None


# -- the running editor --

def _record_path() -> Path:
    return cache_root() / "window.json"


def _call(record: dict, method: str, path: str, body: dict | None = None, timeout: float = 2.0) -> tuple[int, object]:
    conn = http.client.HTTPConnection("127.0.0.1", int(record["port"]), timeout=timeout)  # never through a proxy
    try:
        conn.request(method, path, body=None if body is None else json.dumps(body).encode(),
                     headers={"X-OpenDocs-Token": str(record["token"]), "Content-Type": "application/json"})
        res = conn.getresponse()
        return res.status, json.loads(res.read() or b"null")
    finally:
        conn.close()


def running() -> dict | None:
    """Where the editor that is already running listens ({"port", "token", "pid"}), or None."""
    try:
        record = json.loads(_record_path().read_text(encoding="utf-8"))
        status, _ = _call(record, "GET", "/api/docs")
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return None  # no record, or the editor that wrote it is gone
    return record if status == 200 else None


def _address(record: dict, doc_id: str | None) -> str:
    return f"http://127.0.0.1:{record['port']}/?t={record['token']}&w=1" + (f"#doc={doc_id}" if doc_id else "")


# -- what the person is told --

def tell(message: str) -> None:
    """An error that stops the start: a message box where there is no console (pythonw.exe), else stderr."""
    if os.name == "nt" and (sys.stderr is None or getattr(sys.stderr, "opendocs_log", False)):
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, TITLE, 0x10)  # MB_ICONERROR
    if sys.stderr is not None:
        print(message, file=sys.stderr, flush=True)


def _log_to_file() -> None:
    """pythonw.exe: sys.stdout and sys.stderr are None; what would be printed goes to window.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        out = open(_private_dir(cache_root()) / "window.log", "w", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return
    out.opendocs_log = True
    sys.stdout = sys.stdout or out
    sys.stderr = sys.stderr or out


def main(file: str | None = None, *, port: int | None = None, verbose: bool = False) -> int:
    from .server import ApiError, make_server

    _log_to_file()
    file = os.path.abspath(file) if file else None
    browser = find_browser()

    record = running()
    if record is not None:
        doc_id = None
        if file:
            try:
                status, answer = _call(record, "POST", "/api/open", {"path": file}, timeout=120.0)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                status, answer = 0, {"error": str(exc)}
            if status != 200 or not isinstance(answer, dict):
                tell(f"문서를 열 수 없습니다.\n{file}\n\n{answer.get('error') if isinstance(answer, dict) else status}")
                return 1
            doc_id = answer.get("id")
        url = _address(record, doc_id)
        if browser is None or open_window(browser, url) is None:
            webbrowser.open(url)
        return 0

    try:
        server = make_server(port, verbose=verbose)
    except OSError as exc:
        tell(f"편집기를 시작할 수 없습니다.\n{exc}")
        return 1
    doc_id = None
    if file:
        try:
            doc_id = server.session.open(file).id
        except ApiError as exc:
            server.server_close()
            tell(f"문서를 열 수 없습니다.\n{file}\n\n{exc}")
            return 1
    record = {"port": server.server_address[1], "token": server.session.token, "pid": os.getpid()}
    try:
        _write_private(_private_dir(cache_root()) / "window.json", json.dumps(record).encode())
    except OSError as exc:  # the editor works without it; the next file opens in an editor of its own
        print(f"cannot write {_record_path()}: {exc}", file=sys.stderr, flush=True)
    threading.Thread(target=server.serve_forever, name="editor-server", daemon=True).start()
    try:
        return _until_closed(server, browser, _address(record, doc_id))
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            if json.loads(_record_path().read_text(encoding="utf-8")) == record:
                _record_path().unlink()
        except (OSError, ValueError):
            pass
        server.shutdown()
        server.server_close()


def _until_closed(server, browser: str | None, url: str) -> int:
    """Show the window and wait until the last one is closed."""
    process = open_window(browser, url) if browser else None
    started = time.monotonic()
    fallback = False
    if process is None:
        fallback = True
        webbrowser.open(url)
    while True:
        time.sleep(0.25)
        now = time.monotonic()
        if server.windows:
            continue
        if not server.window_seen:
            if not fallback and now - started > START_WAIT:  # it started but shows nothing (a broken profile, a sandbox)
                fallback = True
                print(f"{browser} shows no window; trying the default browser", file=sys.stderr, flush=True)
                webbrowser.open(url)
            if now - started > START_LIMIT:
                tell(f"편집기 창을 열 수 없습니다.\nMicrosoft Edge나 Chrome을 설치한 뒤 다시 실행해 주세요.\n\n기록: {cache_root()}")
                return 1
            continue
        gone = process is None or process.poll() is not None
        if now - server.last_used > (GRACE if gone else GRACE_RUNNING):
            return 0


__all__ = ["find_browser", "main", "open_window", "running"]
