"""A small Chrome DevTools Protocol client (standard library only) for the
browser editor tests: launches headless Chrome, evaluates JavaScript, sends
keys, mouse clicks and IME composition, takes screenshots."""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

CANDIDATES = [
    os.environ.get("OPENDOCS_HWP_CHROME", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
]


def find_chrome() -> str | None:
    for c in CANDIDATES:
        if not c:
            continue
        if os.path.isabs(c) and os.path.exists(c):
            return c
        found = shutil.which(c)
        if found:
            return found
    return None


class CDPError(RuntimeError):
    pass


class WebSocket:
    def __init__(self, url: str) -> None:
        assert url.startswith("ws://")
        host_port, path = url[5:].split("/", 1)
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CDPError("websocket handshake failed")
            buf += chunk
        head, self.rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CDPError(head.decode(errors="replace"))

    def _read(self, n: int) -> bytes:
        while len(self.rest) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise CDPError("websocket closed")
            self.rest += chunk
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def send(self, text: str) -> None:
        data = text.encode()
        header = bytearray([0x81])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 1 << 16:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        self.sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self) -> str:
        message = b""
        while True:
            b0, b1 = self._read(2)
            opcode = b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                (n,) = struct.unpack(">H", self._read(2))
            elif n == 127:
                (n,) = struct.unpack(">Q", self._read(8))
            payload = self._read(n)
            if opcode == 0x9:  # ping
                continue
            if opcode == 0x8:
                raise CDPError("websocket closed by Chrome")
            message += payload
            if b0 & 0x80:
                return message.decode()

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class Chrome:
    """Headless Chrome with one page."""

    def __init__(self, width: int = 1280, height: int = 900) -> None:
        exe = find_chrome()
        if not exe:
            raise CDPError("Chrome not found")
        self.profile = tempfile.mkdtemp(prefix="opendocs-chrome-")
        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.profile}",
             "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-gpu",
             "--disable-background-networking", "--disable-sync", "--mute-audio", f"--window-size={width},{height}",
             "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = Path(self.profile) / "DevToolsActivePort"
        deadline = time.time() + 20
        while not port_file.exists() or not port_file.read_text().strip():
            if time.time() > deadline or self.proc.poll() is not None:
                self.close()
                raise CDPError("Chrome did not start")
            time.sleep(0.05)
        port = int(port_file.read_text().split()[0])
        pages = []
        while time.time() < deadline:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list") as r:
                pages = [t for t in json.load(r) if t.get("type") == "page"]
            if pages:
                break
            time.sleep(0.05)
        self.ws = WebSocket(pages[0]["webSocketDebuggerUrl"])
        self.counter = 0
        self.events: list[dict] = []
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    def call(self, method: str, **params):
        self.counter += 1
        mid = self.counter
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            try:
                msg = json.loads(self.ws.recv())
            except TimeoutError:
                # a page that does not answer: say where its script is when the debugger was on (an endless loop of the
                # app), else it is a machine too busy to run the page (the message says which)
                where = f"; the page's script is at\n{self.hang_stack()}" if getattr(self, "watching", False) else \
                    " (no debugger: call watch_hangs() before to see where a stuck page is)"
                raise CDPError(f"{method}: no answer in 30 s{where}") from None
            if msg.get("id") == mid:
                if "error" in msg:
                    raise CDPError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            if not str(msg.get("method", "")).startswith("Debugger."):  # (every parsed script reports itself)
                self.events.append(msg)
            if msg.get("method") == "Page.javascriptDialogOpening":
                # e.g. "leave with unsaved changes?" when a test navigates away: accept it,
                # or the pending call would wait for an answer forever
                self.counter += 1
                self.ws.send(json.dumps({"id": self.counter, "method": "Page.handleJavaScriptDialog",
                                         "params": {"accept": True}}))

    def watch_hangs(self) -> None:
        """Turn the debugger on, so that :meth:`hang_stack` can interrupt a page that is stuck in a loop."""
        self.call("Debugger.enable")
        self.watching = True

    def hang_stack(self, wait: float = 10.0) -> str:
        """The JavaScript stack of a page that stopped answering (an endless loop), one frame per line.

        Pauses the page with ``Debugger.pause`` (the debugger interrupts running script; other commands would queue
        behind it) and reads the call frames of the pause event, then ends the script. The debugger has to be on
        before the page hangs (:meth:`watch_hangs`): a page that is stuck cannot start it."""
        self.ws.sock.settimeout(2)
        try:
            self.counter += 1
            self.ws.send(json.dumps({"id": self.counter, "method": "Debugger.pause"}))
            deadline = time.time() + wait
            while time.time() < deadline:
                try:
                    msg = json.loads(self.ws.recv())
                except (socket.timeout, TimeoutError):
                    continue
                if msg.get("method") == "Debugger.paused":
                    frames = msg["params"]["callFrames"]
                    for method in ("Debugger.resume", "Debugger.disable", "Runtime.terminateExecution"):
                        self.counter += 1  # end the stuck script so the browser can be used again
                        self.ws.send(json.dumps({"id": self.counter, "method": method}))
                    return "\n".join(
                        f"  {f['functionName'] or '(anonymous)'}  {f['url'].rsplit('/', 1)[-1]}:"
                        f"{f['location']['lineNumber'] + 1}:{f['location']['columnNumber'] + 1}" for f in frames[:25])
            return "(the page did not pause)"
        except (CDPError, OSError) as exc:
            return f"(no stack: {exc})"
        finally:
            self.ws.sock.settimeout(30)

    def errors(self) -> list[str]:
        out = []
        for e in self.events:
            if e.get("method") == "Runtime.exceptionThrown":
                d = e["params"]["exceptionDetails"]
                out.append(d.get("exception", {}).get("description") or d.get("text", ""))
            elif e.get("method") == "Runtime.consoleAPICalled" and e["params"].get("type") == "error":
                out.append(" ".join(str(a.get("value", a.get("description", ""))) for a in e["params"]["args"]))
        return out

    def js(self, expression: str, *, wait: bool = True):
        res = self.call("Runtime.evaluate", expression=expression, awaitPromise=wait, returnByValue=True)
        if "exceptionDetails" in res:
            d = res["exceptionDetails"]
            raise CDPError(d.get("exception", {}).get("description") or d.get("text"))
        return res.get("result", {}).get("value")

    def navigate(self, url: str) -> None:
        self.call("Page.navigate", url=url)

    def wait(self, expression: str, timeout: float = 15.0):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                last = self.js(expression)
            except CDPError:
                last = None
            if last:
                return last
            time.sleep(0.05)
        raise CDPError(f"timed out waiting for {expression!r} (errors: {self.errors()[:3]})")

    # -- input --

    KEYS = {
        "Enter": (13, "\r"), "Backspace": (8, ""), "Delete": (46, ""), "Tab": (9, ""), "Escape": (27, ""),
        "ArrowLeft": (37, ""), "ArrowUp": (38, ""), "ArrowRight": (39, ""), "ArrowDown": (40, ""),
        "Home": (36, ""), "End": (35, ""), "PageUp": (33, ""), "PageDown": (34, ""),
        "Insert": (45, ""), "F3": (114, ""), "F5": (116, ""),"F10": (121, ""), "Alt": (18, ""),
    }

    def key(self, key: str, *, shift: bool = False, meta: bool = False, ctrl: bool = False, alt: bool = False) -> None:
        mods = (1 if alt else 0) | (2 if ctrl else 0) | (4 if meta else 0) | (8 if shift else 0)
        if key in self.KEYS:
            code, text = self.KEYS[key]
            vk = code
        else:
            text = key
            vk = ord(key.upper()) if len(key) == 1 else 0
            code = vk
        params = {"key": key, "code": key if key in self.KEYS else f"Key{key.upper()}" if key.isalpha() else "",
                  "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": mods}
        down = dict(params, type="keyDown")
        if text and not (meta or ctrl):
            down["text"] = text
            down["unmodifiedText"] = text
        else:
            down["type"] = "rawKeyDown"
        self.call("Input.dispatchKeyEvent", **down)
        self.call("Input.dispatchKeyEvent", **dict(params, type="keyUp"))

    def type(self, text: str) -> None:
        self.call("Input.insertText", text=text)

    def compose(self, steps: list[str], commit: str) -> None:
        """IME composition: each step is the composing text; then commit."""
        for s in steps:
            self.call("Input.imeSetComposition", text=s, selectionStart=len(s), selectionEnd=len(s))
        self.call("Input.insertText", text=commit)

    def click(self, x: float, y: float, *, count: int = 1, shift: bool = False) -> None:
        mods = 8 if shift else 0
        for kind in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=count, modifiers=mods)

    def drag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.call("Input.dispatchMouseEvent", type="mousePressed", x=x1, y=y1, button="left", clickCount=1)
        for k in range(1, 6):
            self.call("Input.dispatchMouseEvent", type="mouseMoved", x=x1 + (x2 - x1) * k / 5,
                      y=y1 + (y2 - y1) * k / 5, button="left", buttons=1)
        self.call("Input.dispatchMouseEvent", type="mouseReleased", x=x2, y=y2, button="left", clickCount=1)

    def screenshot(self, path: str | Path) -> None:
        data = self.call("Page.captureScreenshot", format="png")["data"]
        Path(path).write_bytes(base64.b64decode(data))

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass
        if getattr(self, "proc", None):
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)
