"""A headless Chromium browser that turns a page into a PDF (파일 > PDF로 저장, ``convert … 문서.pdf``).

The browser is driven by the DevTools protocol over a pipe (``--remote-debugging-pipe``): it opens no port, so no other
user of the computer can reach it, and the address of the page (which holds the server's token) travels through the pipe,
never on a command line. It runs with a profile folder of its own that is removed afterwards, and it and its child
processes are killed when the job ends or takes too long.

The browser expects the pipe as file descriptors 3 (it reads) and 4 (it writes). A small Python process sets them up and
then becomes the browser (POSIX: exec; Windows: the C runtime hands descriptors down to a child it spawns).
"""

from __future__ import annotations

import base64
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TIMEOUT = 120.0  # seconds for one job (start of the browser, the page, the printing)

_FLAGS = (
    "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
    "--disable-gpu", "--disable-background-networking", "--disable-component-update", "--disable-sync",
    "--disable-breakpad", "--disable-default-apps", "--disable-features=Translate", "--no-pings", "--mute-audio",
    "--hide-scrollbars", "--password-store=basic", "--use-mock-keychain",
)

# (-B: no cache files, they would break the signature of the Mac app its Python is in) runs as `python -c _LAUNCHER READ WRITE BROWSER ARGS...`: makes the two ends descriptors 3 and 4 and becomes the browser
_LAUNCHER = r"""
import os, sys
r, w = int(sys.argv[1]), int(sys.argv[2])
if os.name == "nt":
    import msvcrt, subprocess
    r, w = msvcrt.open_osfhandle(r, os.O_RDONLY), msvcrt.open_osfhandle(w, 0)
a, b = os.dup(r), os.dup(w)
while a < 5:
    a = os.dup(a)
while b < 5:
    b = os.dup(b)
os.dup2(a, 3)
os.dup2(b, 4)
os.close(a)
os.close(b)
args = sys.argv[3:]
try:
    if os.name == "nt":
        sys.exit(os.spawnv(os.P_WAIT, args[0], [subprocess.list2cmdline([x]) for x in args]))
    for fd in (r, w):
        if fd > 4:
            os.close(fd)
    os.execv(args[0], args)
except OSError as exc:
    print("cannot start the browser:", exc, file=sys.stderr)
    sys.exit(127)
"""


class BrowserError(RuntimeError):
    """The browser cannot be started, does not answer, or cannot make the PDF."""


def command(browser: str, profile: str) -> list[str]:
    """The browser's command line. No address and no secret is on it."""
    args = [browser, *_FLAGS, f"--user-data-dir={profile}"]
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        args.append("--no-sandbox")  # Chromium refuses to run as root with its sandbox
    return args + ["about:blank"]


class Headless:
    """One headless browser with one page; a context manager. All waits share the deadline given at the start."""

    def __init__(self, browser: str, *, timeout: float = TIMEOUT) -> None:
        self.deadline = time.monotonic() + timeout
        self.timeout = timeout
        self.browser = shutil.which(browser) or browser
        if not os.path.isfile(self.browser):
            raise BrowserError(f"브라우저를 찾을 수 없습니다 (browser not found): {browser}")
        self.profile = tempfile.mkdtemp(prefix="opendocs-pdf-")
        self.proc: subprocess.Popen | None = None
        self.session: str | None = None
        self.counter = 0
        self._messages: queue.Queue = queue.Queue()
        self._out = self._in = -1
        try:
            self._start()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> "Headless":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _start(self) -> None:
        to_child, self._out = os.pipe()
        self._in, from_child = os.pipe()
        log = open(os.path.join(self.profile, "browser.log"), "wb")
        try:
            args = command(self.browser, self.profile)
            options: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": log}
            if os.name == "nt":
                import msvcrt

                handles = [msvcrt.get_osfhandle(fd) for fd in (to_child, from_child)]
                for handle in handles:
                    os.set_handle_inheritable(handle, True)
                info = subprocess.STARTUPINFO()
                info.lpAttributeList = {"handle_list": list(handles)}
                options.update(startupinfo=info, creationflags=subprocess.CREATE_NO_WINDOW)
                python = sys.executable.replace("pythonw.exe", "python.exe")
                if not os.path.isfile(python):
                    python = sys.executable
                ends = [str(h) for h in handles]
            else:
                options.update(pass_fds=(to_child, from_child), start_new_session=True)
                python = sys.executable
                ends = [str(to_child), str(from_child)]
            try:
                self.proc = subprocess.Popen([python, "-I", "-S", "-B", "-c", _LAUNCHER, *ends, *args], **options)
            except OSError as exc:
                raise BrowserError(f"브라우저를 시작할 수 없습니다 (cannot start the browser): {exc}") from None
        finally:
            log.close()
            os.close(to_child)
            os.close(from_child)
        threading.Thread(target=self._reader, args=(self._in,), name="headless-reader", daemon=True).start()
        target = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        self.call("Page.enable")

    def _reader(self, fd: int) -> None:
        """Messages are JSON texts, each ended by a NUL byte. None is put last: the browser is gone."""
        parts: list[bytes] = []
        try:
            while True:
                chunk = os.read(fd, 1 << 20)
                if not chunk:
                    break
                while (end := chunk.find(b"\0")) >= 0:
                    parts.append(chunk[:end])
                    self._messages.put(b"".join(parts))
                    parts = []
                    chunk = chunk[end + 1:]
                if chunk:
                    parts.append(chunk)
        except OSError:
            pass
        finally:
            self._messages.put(None)
            try:
                os.close(fd)
            except OSError:
                pass

    def _last_words(self) -> str:
        try:
            lines = Path(self.profile, "browser.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
        except OSError:
            return ""
        return f" ({lines[-1][:300]})" if lines else ""

    def _next(self, what: str) -> dict:
        left = self.deadline - time.monotonic()
        try:
            raw = self._messages.get(timeout=max(left, 0.001))
        except queue.Empty:
            raise BrowserError(f"브라우저가 {self.timeout:.0f}초 안에 답하지 않았습니다 "
                               f"(the browser did not answer in time: {what})") from None
        if raw is None:
            self._messages.put(None)
            raise BrowserError(f"브라우저가 끝나 버렸습니다 (the browser ended: {what}){self._last_words()}")
        try:
            return json.loads(raw)
        except ValueError:
            raise BrowserError(f"the browser sent something that is not JSON ({what})") from None

    def call(self, method: str, **params) -> dict:
        self.counter += 1
        mid = self.counter
        message = {"id": mid, "method": method, "params": params}
        if self.session and not method.startswith("Target."):
            message["sessionId"] = self.session
        self._send(message, method)
        while True:
            answer = self._next(method)
            if answer.get("id") == mid:
                if "error" in answer:
                    raise BrowserError(f"{method}: {answer['error'].get('message', answer['error'])}")
                return answer.get("result", {})
            if answer.get("method") == "Page.javascriptDialogOpening":  # nothing may wait for a person
                self.counter += 1
                self._send({"id": self.counter, "sessionId": self.session, "method": "Page.handleJavaScriptDialog",
                            "params": {"accept": False}}, method)

    def _send(self, message: dict, what: str) -> None:
        data = json.dumps(message).encode() + b"\0"
        try:
            while data:
                data = data[os.write(self._out, data):]
        except OSError:
            raise BrowserError(f"브라우저가 끝나 버렸습니다 (the browser ended: {what}){self._last_words()}") from None

    # -- the page --

    def js(self, expression: str):
        """The value of a JavaScript expression in the page (a promise is waited for)."""
        answer = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in answer:
            detail = answer["exceptionDetails"]
            text = detail.get("exception", {}).get("description") or detail.get("text") or "error in the page"
            raise BrowserError(text.split("\n    at ")[0].removeprefix("Error: "))
        return answer.get("result", {}).get("value")

    def navigate(self, url: str) -> None:
        answer = self.call("Page.navigate", url=url)
        if answer.get("errorText"):
            raise BrowserError(f"the page cannot be loaded: {answer['errorText']}")

    def wait(self, expression: str, what: str) -> None:
        """Wait until `expression` is true in the page."""
        while True:
            try:
                if self.js(expression):
                    return
            except BrowserError:
                if time.monotonic() >= self.deadline or self.proc is None or self.proc.poll() is not None:
                    raise
            if time.monotonic() >= self.deadline:
                raise BrowserError(f"{what}: {self.timeout:.0f}초 안에 준비되지 않았습니다 (timed out)")
            time.sleep(0.05)

    def pdf(self) -> bytes:
        """The page as a PDF: paper sizes from its ``@page`` rules, backgrounds, no header or footer of the browser."""
        handle = self.call("Page.printToPDF", preferCSSPageSize=True, printBackground=True, displayHeaderFooter=False,
                           marginTop=0, marginBottom=0, marginLeft=0, marginRight=0,
                           transferMode="ReturnAsStream")["stream"]
        chunks = []
        while True:
            part = self.call("IO.read", handle=handle, size=1 << 20)
            data = part.get("data", "")
            chunks.append(base64.b64decode(data) if part.get("base64Encoded") else data.encode("latin-1"))
            if part.get("eof"):
                break
        self.call("IO.close", handle=handle)
        out = b"".join(chunks)
        if not out.startswith(b"%PDF-"):
            raise BrowserError("the browser did not make a PDF")
        return out

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None:
            if proc.poll() is None and self._out >= 0:
                try:
                    self.counter += 1
                    self._send({"id": self.counter, "method": "Browser.close"}, "Browser.close")
                    proc.wait(3)
                except (BrowserError, subprocess.TimeoutExpired):
                    pass
            _kill_tree(proc)
        if self._out >= 0:
            try:
                os.close(self._out)
            except OSError:
                pass
            self._out = -1
        for _ in range(20):  # Windows: files stay locked for a moment after a process ends
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                break
            time.sleep(0.1)


def _kill_tree(proc: subprocess.Popen) -> None:
    """End the browser and every process it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # its own session (start_new_session): the children are in the group
        except (ProcessLookupError, PermissionError):
            pass
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()


#: Waits until the fonts and pictures of the built pages are there, then two frames so that they are laid out.
READY_JS = """(async () => {
  await Promise.all([...document.fonts].map(f => f.load().catch(() => {})));
  await document.fonts.ready;
  const urls = [...new Set([...document.querySelectorAll('#print-root image[href], #print-root img[src]')]
    .map(e => e.getAttribute('href') || e.getAttribute('src')))];
  await Promise.all(urls.map(src => new Promise(done => {
    const img = new Image();
    img.onload = img.onerror = () => done();
    img.src = src;
  })));
  await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
  return true;
})()"""
