"""Stands in for a Chromium browser in test_desktop.py: `fake_browser.py LOG --app=URL --user-data-dir=DIR ...` shows
one "window" (the page is fetched, then a WebSocket to /api/window is held) until the file LOG.close appears."""

import base64
import http.client
import json
import os
import socket
import sys
import time
from urllib.parse import parse_qs, urlsplit

log, args = sys.argv[1], sys.argv[2:]
url = next(a[len("--app="):] for a in args if a.startswith("--app="))
parts = urlsplit(url)
token = parse_qs(parts.query)["t"][0]


def get(path):
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=30)
    conn.request("GET", path, headers={"X-OpenDocs-Token": token})
    res = conn.getresponse()
    body = res.read()
    conn.close()
    return res.status, body


status, page = get("/")
docs = json.loads(get("/api/docs")[1])
sock = socket.create_connection((parts.hostname, parts.port))
key = base64.b64encode(os.urandom(16)).decode()
sock.sendall((f"GET /api/window?t={token} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
              f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
answer = sock.recv(4096).decode()
with open(log, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"url": url, "args": args, "status": status, "page": "<title>" in page.decode(), "docs": docs,
                         "socket": answer.split("\r\n")[0]}) + "\n")
while not os.path.exists(log + ".close"):
    time.sleep(0.05)
sock.close()
