"""A very small PDF reader for the tests of PDF로 저장: page sizes, text, title, picture objects. It reads what Chromium
(Skia) and macOS (Quartz) write: classic objects and Flate streams. Text is read only from fonts with a ToUnicode map as
Chromium writes them."""

from __future__ import annotations

import re
import zlib

_OBJ = re.compile(rb"(?<![\d])(\d+) (\d+) obj\b")
_REF = rb"(\d+) 0 R"


class Pdf:
    def __init__(self, data: bytes) -> None:
        assert data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:], "not a whole PDF"
        self.data = data
        self.objects: dict[int, tuple[bytes, bytes | None]] = {}  # number -> (dictionary text, raw stream)
        pos = 0
        while m := _OBJ.search(data, pos):
            end = data.find(b"endobj", m.end())
            start = data.find(b"stream", m.end())
            stream = None
            if 0 <= start < end:
                head = data[m.end():start]
                begin = start + 6 + (2 if data[start + 6:start + 8] == b"\r\n" else 1)
                length = re.search(rb"/Length (\d+)(?! 0 R)", head)
                stop = begin + int(length.group(1)) if length else data.find(b"endstream", begin)
                stream = data[begin:stop]
                end = data.find(b"endobj", stop)
            else:
                head = data[m.end():end]
            self.objects[int(m.group(1))] = (head, stream)
            pos = end + 6

    def head(self, n: int) -> bytes:
        return self.objects[n][0]

    def stream(self, n: int) -> bytes:
        head, raw = self.objects[n]
        if raw is None:
            return b""
        return zlib.decompressobj().decompress(raw) if b"FlateDecode" in head else raw

    def _value(self, head: bytes, key: bytes) -> bytes:
        """The text after /key in a dictionary, a reference followed."""
        m = re.search(rb"/" + key + rb"(?![A-Za-z])\s*", head)
        if not m:
            return b""
        rest = head[m.end():]
        ref = re.match(_REF, rest)
        return self.head(int(ref.group(1))) if ref else rest

    def pages(self) -> list[int]:
        """The page objects in reading order."""
        root = next(n for n, (h, _) in self.objects.items() if re.search(rb"/Type\s*/Catalog", h))
        top = int(re.search(rb"/Pages " + _REF, self.head(root)).group(1))

        def walk(n: int):
            head = self.head(n)
            if re.search(rb"/Type\s*/Pages", head):
                for kid in re.findall(_REF, re.search(rb"/Kids\s*\[([^\]]*)\]", head).group(1)):
                    yield from walk(int(kid))
            else:
                yield n

        return list(walk(top))

    def sizes_mm(self) -> list[tuple[float, float]]:
        out = []
        for n in self.pages():
            node = n
            while not (box := re.search(rb"/MediaBox\s*\[([^\]]*)\]", self.head(node))):
                node = int(re.search(rb"/Parent " + _REF, self.head(node)).group(1))
            x0, y0, x1, y1 = (float(v) for v in box.group(1).split())
            out.append(((x1 - x0) * 25.4 / 72, (y1 - y0) * 25.4 / 72))
        return out

    def title(self) -> str:
        for head, _ in self.objects.values():
            m = re.search(rb"/Title\s*(\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>)", head, re.S)
            if m and (b"/Producer" in head or b"/Creator" in head):
                return _string(m.group(1))
        return ""

    def images(self) -> list[int]:
        return [n for n, (h, _) in self.objects.items() if re.search(rb"/Subtype\s*/Image", h)]

    # -- text --

    def text(self, page: int) -> str:
        """The text of page `page` (0-based), in drawing order; spaces only where the file draws them."""
        head = self.head(self.pages()[page])
        refs = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+ 0 R)", head)
        content = b"\n".join(self.stream(int(n)) for n in re.findall(_REF, refs.group(1))) if refs else b""
        return self._draw(content, self._value(head, b"Resources"), set())

    def _names(self, resources: bytes, kind: bytes) -> dict[bytes, int]:
        value = self._value(resources, kind)
        m = re.match(rb"\s*<<(.*?)>>", value, re.S)
        return {a: int(b) for a, b in re.findall(rb"/([^\s/<>\[\]]+)\s+" + _REF, m.group(1))} if m else {}

    def _cmap(self, font: int) -> tuple[int, dict[int, str]]:
        head = self.head(font)
        width = 2 if re.search(rb"/Subtype\s*/Type0", head) else 1
        ref = re.search(rb"/ToUnicode " + _REF, head)
        table: dict[int, str] = {}
        if ref:
            data = self.stream(int(ref.group(1)))
            for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
                for code, uni in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
                    table[int(code, 16)] = bytes.fromhex(uni.decode()).decode("utf-16-be", "replace")
            for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
                for lo, hi, rest in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])", block):
                    lo_, hi_ = int(lo, 16), int(hi, 16)
                    if rest.startswith(b"["):
                        for k, uni in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", rest)):
                            table[lo_ + k] = bytes.fromhex(uni.decode()).decode("utf-16-be", "replace")
                    else:
                        start = int(rest[1:-1], 16)
                        for k in range(hi_ - lo_ + 1):
                            table[lo_ + k] = chr(start + k)
        return width, table

    def _draw(self, content: bytes, resources: bytes, seen: set) -> str:
        fonts = self._names(resources, b"Font")
        forms = self._names(resources, b"XObject")
        current: tuple[int, dict[int, str]] = (1, {})
        out: list[str] = []
        token = re.compile(rb"/([^\s/<>\[\]()]+)\s+[\d.]+\s+Tf|<([0-9A-Fa-f\s]*)>|\(((?:\\.|[^\\)])*)\)|/([^\s/<>\[\]()]+)\s+Do", re.S)
        for m in token.finditer(content):
            font, hexed, literal, form = m.groups()
            if font is not None:
                current = self._cmap(fonts[font]) if font in fonts else (1, {})
            elif form is not None:
                n = forms.get(form)
                if n is not None and n not in seen and re.search(rb"/Subtype\s*/Form", self.head(n)):
                    out.append(self._draw(self.stream(n), self._value(self.head(n), b"Resources"), seen | {n}))
            else:
                raw = bytes.fromhex(re.sub(rb"\s", b"", hexed).decode()) if hexed is not None else _unescape(literal)
                width, table = current
                for k in range(0, len(raw), width):
                    out.append(table.get(int.from_bytes(raw[k:k + width], "big"), ""))
        return "".join(out)


def _unescape(raw: bytes) -> bytes:
    names = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}

    def one(m: re.Match) -> bytes:
        e = m.group(1)
        if e[:1].isdigit():
            return bytes([int(e, 8) & 255])
        return names.get(e, e)

    return re.sub(rb"\\([0-7]{1,3}|.)", one, raw, flags=re.S)


def _string(token: bytes) -> str:
    raw = bytes.fromhex(re.sub(rb"\s", b"", token[1:-1]).decode()) if token.startswith(b"<") else _unescape(token[1:-1])
    return raw[2:].decode("utf-16-be") if raw.startswith(b"\xfe\xff") else raw.decode("latin-1")
