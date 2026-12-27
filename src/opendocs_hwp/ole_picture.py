"""The picture of an embedded object, drawn by our own code: a Windows metafile, an enhanced metafile or a DIB.

An OLE object carries a cached "presentation" (``\\x02OlePres000``, MS-OLEDS 2.3.4) that shows it without the program
that owns the data; 한글 and our editor draw it. This module makes one for the objects the editor inserts:

* :func:`sheet_drawing`: the first sheet of an xlsx workbook (column widths, row heights, merged cells, borders, solid
  fills, bold, number formats; formulas show their cached value),
* :func:`icon_drawing`: a page icon with the file name and type, for everything else.

A drawing is a list of primitives in pixels at 96 dpi; :func:`to_wmf` (the default: ``CF_METAFILEPICT``, what the
samples hold [관찰: basic_ole.hwp]), :func:`to_emf` and :func:`to_dib` turn it into bytes.
"""

from __future__ import annotations

import datetime
import io
import math
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from xml.parsers import expat

FACE = "맑은 고딕"
FONT_PX = 15  # 11 pt at 96 dpi
MAX_ROWS = 40
MAX_COLS = 16
MAX_WIDTH = 640
MAX_HEIGHT = 560
MAX_PART = 32 * 1024 * 1024  # unpacked bytes of one XML part we are willing to read
MAX_TEXT = 200
MAX_STYLES = 4000


@dataclass
class Drawing:
    width: int
    height: int
    ops: list = field(default_factory=list)

    def rect(self, x, y, w, h, fill: str | None = None, stroke: str | None = None) -> None:
        self.ops.append(("rect", int(x), int(y), int(w), int(h), fill, stroke))

    def line(self, x1, y1, x2, y2, color: str = "#000000", width: int = 1) -> None:
        self.ops.append(("line", int(x1), int(y1), int(x2), int(y2), color, width))

    def polygon(self, points, fill: str | None = None, stroke: str | None = None, width: int = 1) -> None:
        pts = tuple((int(x), int(y)) for x, y in points)
        if len(pts) > 2:
            self.ops.append(("poly", pts[:4000], fill, stroke, int(width)))

    def vtext(self, x, y, s: str, size: int = FONT_PX, color: str = "#000000", bold: bool = False) -> None:
        """Text turned a quarter to the left (reading upwards), centred on ``y``."""
        s = "".join(c if c >= " " and not 0xD800 <= ord(c) <= 0xDFFF else " " for c in s)
        if s.strip():
            self.ops.append(("vtext", int(x), int(y), s[:MAX_TEXT], int(size), color, bold))

    def text(self, x, y, s: str, size: int = FONT_PX, color: str = "#000000", bold: bool = False, align: str = "l") -> None:
        s = "".join(c if c >= " " and not 0xD800 <= ord(c) <= 0xDFFF else " " for c in s)
        if s.strip():
            self.ops.append(("text", int(x), int(y), s[:MAX_TEXT], int(size), color, bold, align))


def text_width(s: str, size: int = FONT_PX, bold: bool = False) -> int:
    """A rough width: full width for Hangul, CJK and other wide characters, about half for the rest."""
    w = 0.0
    for c in s:
        o = ord(c)
        if o >= 0x1100 and (o <= 0x11FF or 0x2E80 <= o <= 0xA4CF or 0xAC00 <= o <= 0xD7A3 or 0xF900 <= o <= 0xFAFF
                            or 0xFF00 <= o <= 0xFF60 or o >= 0x1F300):
            w += 0.95
        elif c in "il.,:;'|!I ":
            w += 0.3
        elif c in "mwMW%@":
            w += 0.85
        else:
            w += 0.55
    return int(math.ceil(w * size * (1.06 if bold else 1.0)))


def fit(s: str, width: int, size: int = FONT_PX, bold: bool = False) -> str:
    """``s`` cut to ``width`` pixels (with an ellipsis)."""
    if text_width(s, size, bold) <= width:
        return s
    while s and text_width(s + "…", size, bold) > width:
        s = s[:-1]
    return s + "…" if s else ""


# ---------------------------------------------------------------------------
# Icon
# ---------------------------------------------------------------------------


def icon_drawing(name: str, type_label: str, badge: str, color: str = "#5a6b7b") -> Drawing:
    d = Drawing(200, 130)
    d.rect(0, 0, 200, 130, "#ffffff")
    x, y, w, h, c = 76, 8, 48, 62, 14
    for a, b, p, q in ((x, y, x + w - c, y), (x + w - c, y, x + w, y + c), (x + w, y + c, x + w, y + h),
                       (x + w, y + h, x, y + h), (x, y + h, x, y), (x + w - c, y, x + w - c, y + c),
                       (x + w - c, y + c, x + w, y + c)):
        d.line(a, b, p, q, "#777777")
    d.rect(x - 8, y + 28, w + 16, 20, color, color)
    d.text(x + w // 2, y + 31, fit(badge, w + 14, 13, True), 13, "#ffffff", True, "c")
    d.text(100, 80, fit(name, 192, 13), 13, "#000000", False, "c")
    d.text(100, 102, fit(type_label, 192, 12), 12, "#666666", False, "c")
    return d


# ---------------------------------------------------------------------------
# Reading the workbook (bounded, no DTD)
# ---------------------------------------------------------------------------


class UnsafeFile(ValueError):
    """The package is built to exhaust memory or to abuse the XML reader."""


class _Done(Exception):
    pass


def _local(name: str) -> str:
    return name.rsplit(":", 1)[-1]


def parse_part(zf: zipfile.ZipFile, name: str, start=None, end=None, text=None) -> None:
    """Stream one XML part through expat: a DOCTYPE is refused (so no entities), at most ``MAX_PART`` unpacked bytes
    are read. A handler raises ``_Done`` to stop early."""
    parser = expat.ParserCreate()

    def doctype(*_a) -> None:
        raise UnsafeFile(f"{name} has a DOCTYPE; refused")

    parser.StartDoctypeDeclHandler = doctype
    if start:
        parser.StartElementHandler = lambda n, a: start(_local(n), a)
    if end:
        parser.EndElementHandler = lambda n: end(_local(n))
    if text:
        parser.CharacterDataHandler = text
    total = 0
    try:
        with zf.open(name) as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    parser.Parse(b"", True)
                    return
                total += len(chunk)
                if total > MAX_PART:
                    return  # enough: what was read so far is used
                parser.Parse(chunk, False)
    except _Done:
        return
    except (expat.ExpatError, KeyError, zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, EOFError,
            LookupError) as exc:
        if isinstance(exc, UnsafeFile):
            raise
        raise ValueError(f"cannot read {name}: {type(exc).__name__}") from None


def _ref(ref: str) -> tuple[int, int] | None:
    """"B3" -> (row 2, column 1)."""
    m = re.fullmatch(r"\$?([A-Z]{1,3})\$?([0-9]{1,7})", ref or "")
    if not m:
        return None
    col = 0
    for c in m.group(1):
        col = col * 26 + ord(c) - 64
    return int(m.group(2)) - 1, col - 1


def _rels(zf: zipfile.ZipFile, name: str) -> dict[str, str]:
    out: dict[str, str] = {}

    def start(tag, a):
        if tag == "Relationship" and len(out) < 1000:
            out[a.get("Id", "")] = a.get("Target", "")

    if name in zf.namelist():
        parse_part(zf, name, start)
    return out


def _first_sheet(zf: zipfile.ZipFile) -> str | None:
    sheets: list[str] = []

    def start(tag, a):
        if tag == "sheet" and a.get("state", "visible") == "visible":
            sheets.append(a.get("r:id", ""))
            raise _Done

    parse_part(zf, "xl/workbook.xml", start)
    names = zf.namelist()
    if sheets:
        target = _rels(zf, "xl/_rels/workbook.xml.rels").get(sheets[0], "")
        target = target.lstrip("/") if target.startswith("/") else "xl/" + target
        if target in names:
            return target
    found = sorted(n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml"))
    return found[0] if found else None


@dataclass
class _Style:
    numfmt: int = 0
    bold: bool = False
    fill: str | None = None
    borders: dict = field(default_factory=dict)  # side -> width


def _styles(zf: zipfile.ZipFile) -> tuple[list[_Style], dict[int, str]]:
    if "xl/styles.xml" not in zf.namelist():
        return [], {}
    formats: dict[int, str] = {}
    fonts: list[bool] = []
    fills: list[str | None] = []
    borders: list[dict] = []
    xfs: list[_Style] = []
    state = {"in": "", "fill": None, "side": ""}

    def start(tag, a):
        if len(xfs) >= MAX_STYLES:
            raise _Done
        if tag == "numFmt" and len(formats) < MAX_STYLES:
            formats[_int(a.get("numFmtId"))] = a.get("formatCode", "")[:100]
        elif tag in ("fonts", "fills", "borders", "cellXfs", "cellStyleXfs", "dxfs"):
            state["in"] = tag
        elif tag == "font" and state["in"] == "fonts" and len(fonts) < MAX_STYLES:
            fonts.append(False)
        elif tag == "b" and state["in"] == "fonts" and fonts:
            fonts[-1] = a.get("val", "1") not in ("0", "false")
        elif tag == "fill" and state["in"] == "fills" and len(fills) < MAX_STYLES:
            fills.append(None)
        elif tag == "patternFill" and state["in"] == "fills":
            state["fill"] = a.get("patternType")
        elif tag == "fgColor" and state["in"] == "fills" and fills and state["fill"] == "solid":
            rgb = a.get("rgb", "")
            if re.fullmatch(r"[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", rgb):
                fills[-1] = "#" + rgb[-6:].lower()
        elif tag == "border" and state["in"] == "borders" and len(borders) < MAX_STYLES:
            borders.append({})
        elif tag in ("left", "right", "top", "bottom") and state["in"] == "borders" and borders:
            style = a.get("style")
            if style and style != "none":
                borders[-1][tag] = 2 if style in ("medium", "thick", "double") else 1
        elif tag == "xf" and state["in"] == "cellXfs":
            f, fl, b = _int(a.get("fontId")), _int(a.get("fillId")), _int(a.get("borderId"))
            xfs.append(_Style(_int(a.get("numFmtId")), fonts[f] if 0 <= f < len(fonts) else False,
                              fills[fl] if 0 <= fl < len(fills) else None,
                              borders[b] if 0 <= b < len(borders) else {}))

    parse_part(zf, "xl/styles.xml", start)
    return xfs, formats


def _int(v, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _num(v, default: float, lo: float, hi: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return min(max(x, lo), hi) if math.isfinite(x) else default


@dataclass
class _Sheet:
    cells: dict = field(default_factory=dict)  # (row, col) -> (type, raw value, style)
    widths: dict = field(default_factory=dict)  # col -> px
    heights: dict = field(default_factory=dict)  # row -> px
    merges: list = field(default_factory=list)  # (r1, c1, r2, c2)
    default_width: int = 64
    default_height: int = 20
    origin: tuple[int, int] = (0, 0)


def _read_sheet(zf: zipfile.ZipFile, name: str) -> _Sheet:
    s = _Sheet()
    st = {"row": -1, "col": -1, "cell": None, "buf": [], "take": False, "first": None, "count": 0}

    def start(tag, a):
        if tag == "sheetFormatPr":
            if a.get("defaultColWidth"):
                s.default_width = int(_num(a["defaultColWidth"], 8.43, 0, 255) * 7 + 5)
            s.default_height = int(_num(a.get("defaultRowHeight"), 15, 0, 409) * 4 / 3) or 20
        elif tag == "col":
            lo, hi = _int(a.get("min"), 1), _int(a.get("max"), 1)
            px = 0 if a.get("hidden") in ("1", "true") else int(_num(a.get("width"), 8.43, 0, 255) * 7 + 5)
            for c in range(max(lo, 1), min(hi, lo + 1000) + 1):
                if len(s.widths) < 20000:
                    s.widths[c - 1] = px
        elif tag == "row":
            r = _int(a.get("r"), st["row"] + 2) - 1
            st["row"], st["col"] = r, -1
            if st["first"] is not None and r >= st["first"] + MAX_ROWS:
                st["take"] = False
            if a.get("ht") and len(s.heights) < 20000:
                s.heights[r] = int(_num(a["ht"], 15, 0, 409) * 4 / 3)
            if a.get("hidden") in ("1", "true"):
                s.heights[r] = 0
        elif tag == "c":
            at = _ref(a.get("r", ""))
            if at is None:
                at = (max(st["row"], 0), st["col"] + 1)
            st["row"], st["col"] = at
            st["cell"] = [at, a.get("t", "n"), "", _int(a.get("s"))]
        elif tag in ("v", "t") and st["cell"] is not None:
            st["take"] = True
            st["buf"] = []
        elif tag == "mergeCell":
            a_, _, b_ = a.get("ref", "").partition(":")
            p, q = _ref(a_), _ref(b_)
            if p and q and len(s.merges) < 500:
                s.merges.append((min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])))

    def end(tag):
        if tag in ("v", "t") and st["take"] and st["cell"] is not None:
            st["cell"][2] = (st["cell"][2] + "".join(st["buf"]))[:MAX_TEXT]
            st["take"] = False
        elif tag == "c" and st["cell"] is not None:
            at, kind, value, style = st["cell"]
            st["cell"] = None
            if st["first"] is None:
                st["first"] = at[0]
            st["count"] += 1
            if st["count"] > 20000:
                raise _Done
            if at[0] < st["first"] + MAX_ROWS:
                s.cells[at] = (kind, value, style)

    def text(data):
        if st["take"] and sum(map(len, st["buf"])) < MAX_TEXT:
            st["buf"].append(data[:MAX_TEXT])

    parse_part(zf, name, start, end, text)
    return s


def _shared_strings(zf: zipfile.ZipFile, wanted: set[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    if not wanted or "xl/sharedStrings.xml" not in zf.namelist():
        return out
    st = {"index": -1, "take": False, "buf": "", "skip": 0}
    top = max(wanted)

    def start(tag, a):
        if tag == "si":
            st["index"] += 1
            st["buf"] = ""
        elif tag == "rPh":  # phonetic guide, not part of the text
            st["skip"] += 1
        elif tag == "t" and not st["skip"]:
            st["take"] = True

    def end(tag):
        if tag == "t":
            st["take"] = False
        elif tag == "rPh":
            st["skip"] -= 1
        elif tag == "si":
            if st["index"] in wanted:
                out[st["index"]] = st["buf"]
            if st["index"] >= top:
                raise _Done

    def text(data):
        if st["take"] and st["index"] in wanted and len(st["buf"]) < MAX_TEXT:
            st["buf"] += data[:MAX_TEXT]

    parse_part(zf, "xl/sharedStrings.xml", start, end, text)
    return out


DATE_IDS = {14, 15, 16, 17, 27, 28, 29, 30, 31, 36, 50, 51, 52, 53, 54, 57, 58}
TIME_IDS = {18, 19, 20, 21, 32, 33, 34, 35, 45, 46, 47, 55, 56}
BUILTIN = {1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 37: "#,##0", 38: "#,##0",
           39: "#,##0.00", 40: "#,##0.00"}


def format_number(value: float, numfmt: int, code: str | None) -> str:
    """A cell value as a spreadsheet would show it, for the common number formats."""
    code = BUILTIN.get(numfmt) if code is None else code
    bare = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.', "", (code or "").split(";")[0]).lower()
    is_date = numfmt in DATE_IDS or numfmt == 22 or bool(re.search(r"[yd]", bare))
    is_time = numfmt in TIME_IDS or numfmt == 22 or bool(re.search(r"[hs]", bare))
    if (is_date or is_time) and 0 <= value < 2958466:
        t = datetime.datetime(1899, 12, 30) + datetime.timedelta(seconds=round(value * 86400))
        parts = []
        if is_date:
            parts.append(t.strftime("%Y-%m-%d"))
        if is_time:
            parts.append(t.strftime("%H:%M:%S" if "s" in bare or numfmt in (19, 21) else "%H:%M"))
        return " ".join(parts)
    if code and re.search(r"[0#]", bare):
        percent = "%" in bare
        decimals = len(re.match(r"[0#]*", bare.split(".", 1)[1]).group()) if "." in bare else 0
        v = value * 100 if percent else value
        if abs(v) < 1e15:
            out = format(v, ("," if "," in bare else "") + f".{min(decimals, 10)}f")
            return out + ("%" if percent else "")
    if value == int(value) and abs(value) < 1e11:
        return str(int(value))
    return f"{value:.10g}"


def sheet_drawing(data: bytes) -> Drawing | None:
    """The used range of the first visible sheet of an xlsx file; ``None`` when it shows nothing."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            name = _first_sheet(zf)
            if name is None:
                return None
            sheet = _read_sheet(zf, name)
            xfs, formats = _styles(zf)
            keys = [k for k in sheet.cells]
            if not keys and not sheet.merges:
                return None
            r0 = min((k[0] for k in keys), default=0)
            c0 = min((k[1] for k in keys), default=0)
            r1 = max((k[0] for k in keys), default=0)
            c1 = max((k[1] for k in keys), default=0)
            for a, b, c, d_ in sheet.merges:
                if a <= r0 + MAX_ROWS and b <= c0 + MAX_COLS:
                    r1, c1 = max(r1, c), max(c1, d_)
            r1, c1 = min(r1, r0 + MAX_ROWS - 1), min(c1, c0 + MAX_COLS - 1)
            wanted = {_int(v[1], -1) for k, v in sheet.cells.items() if v[0] == "s" and k[1] <= c1 and k[0] <= r1}
            strings = _shared_strings(zf, wanted - {-1})
    except (zipfile.BadZipFile, OSError, zlib.error, NotImplementedError, RuntimeError) as exc:
        raise ValueError(f"cannot read the workbook: {type(exc).__name__}") from None

    xs, ys = [0], [0]
    for c in range(c0, c1 + 1):
        w = sheet.widths.get(c, sheet.default_width)
        if xs[-1] + w > MAX_WIDTH and len(xs) > 1:
            break
        xs.append(xs[-1] + min(w, MAX_WIDTH))
    for r in range(r0, r1 + 1):
        h = sheet.heights.get(r, sheet.default_height)
        if ys[-1] + h > MAX_HEIGHT and len(ys) > 1:
            break
        ys.append(ys[-1] + min(h, MAX_HEIGHT))
    if xs[-1] <= 0 or ys[-1] <= 0:
        return None
    nc, nr = len(xs) - 1, len(ys) - 1
    d = Drawing(xs[-1] + 1, ys[-1] + 1)
    d.rect(0, 0, d.width, d.height, "#ffffff")

    covered: dict[tuple[int, int], tuple[int, int]] = {}  # cell -> the first cell of its merged region
    span: dict[tuple[int, int], tuple[int, int]] = {}  # first cell -> (rows, columns)
    for a, b, c, e in sheet.merges:
        ra, ca = max(a - r0, 0), max(b - c0, 0)
        rb, cb = min(c - r0, nr - 1), min(e - c0, nc - 1)
        if ra > rb or ca > cb or (rb - ra + 1) * (cb - ca + 1) > 4000:
            continue
        span[ra, ca] = (rb - ra + 1, cb - ca + 1)
        for i in range(ra, rb + 1):
            for j in range(ca, cb + 1):
                covered[i, j] = (ra, ca)

    def cell(i, j):
        return sheet.cells.get((i + r0, j + c0))

    def style_of(i, j) -> _Style:
        v = cell(i, j)
        return xfs[v[2]] if v and 0 <= v[2] < len(xfs) else _Style()

    def box(i, j):
        rows, cols = span.get((i, j), (1, 1))
        return xs[j], ys[i], xs[j + cols] - xs[j], ys[i + rows] - ys[i]

    anchors = [(i, j) for i in range(nr) for j in range(nc) if covered.get((i, j), (i, j)) == (i, j)]
    for i, j in anchors:
        x, y, w, h = box(i, j)
        if w and h:
            st = style_of(i, j)
            if st.fill:
                d.rect(x, y, w + 1, h + 1, st.fill, "#d4d4d4")
            else:
                d.rect(x, y, w + 1, h + 1, None, "#d4d4d4")
    for i, j in anchors:
        x, y, w, h = box(i, j)
        sides = style_of(i, j).borders
        for side, a in (("left", (x, y, x, y + h)), ("right", (x + w, y, x + w, y + h)), ("top", (x, y, x + w, y)),
                        ("bottom", (x, y + h, x + w, y + h))):
            if side in sides and w and h:
                d.line(*a, "#000000", sides[side])
    for i, j in anchors:
        v = cell(i, j)
        if not v:
            continue
        kind, raw, _s = v
        x, y, w, h = box(i, j)
        if not w or not h or raw == "":
            continue
        st = style_of(i, j)
        align = "l"
        if kind == "s":
            s = strings.get(_int(raw, -1), "")
        elif kind in ("str", "inlineStr", "d"):
            s = raw
        elif kind == "b":
            s, align = ("TRUE" if raw.strip() == "1" else "FALSE"), "c"
        elif kind == "e":
            s, align = raw, "c"
        else:
            try:
                number = float(raw)
                s = format_number(number, st.numfmt, formats.get(st.numfmt)) if math.isfinite(number) else raw
            except (ValueError, OverflowError):
                s = raw
            align = "r"
        s = s.replace("\r", "").split("\n")[0]
        room = w - 6
        if align == "l":  # text runs into the empty cells to its right, as in a spreadsheet
            k = j + span.get((i, j), (1, 1))[1]
            need = text_width(s, FONT_PX, st.bold)
            while room < need and k < nc and (i, k) not in covered and not (cell(i, k) and cell(i, k)[1] != ""):
                k += 1
                room = xs[k] - x - 6
        if align == "r" and text_width(s, FONT_PX, st.bold) > room:
            s = "#" * max(1, room // text_width("#"))
        s = fit(s, room, FONT_PX, st.bold)
        tx = x + 3 if align == "l" else x + w - 3 if align == "r" else x + w // 2
        d.text(tx, y + max(h - FONT_PX - 3, 0), s, FONT_PX, "#000000", st.bold, align)
    return d


# ---------------------------------------------------------------------------
# Metafiles
# ---------------------------------------------------------------------------

ALIGN_WMF = {"l": 0, "r": 2, "c": 6}


def _colorref(c: str) -> int:
    return int(c[1:3], 16) | int(c[3:5], 16) << 8 | int(c[5:7], 16) << 16


def to_wmf(d: Drawing) -> bytes:
    """A Windows metafile without placeable header (the form of ``CF_METAFILEPICT`` in the samples). Text is cp949
    with the Hangul charset; characters cp949 does not have become ``?``."""
    records: list[bytes] = []
    largest = 0
    objects: dict[tuple, int] = {}

    def rec(fn: int, params: bytes = b"") -> None:
        nonlocal largest
        if len(params) % 2:
            params += b"\x00"
        size = 3 + len(params) // 2
        largest = max(largest, size)
        records.append(struct.pack("<IH", size, fn) + params)

    def obj(key: tuple, make) -> None:
        if key not in objects:
            make()
            objects[key] = len(objects)
        if state.get(key[0]) != objects[key]:
            rec(0x012D, struct.pack("<H", objects[key]))  # SELECTOBJECT
            state[key[0]] = objects[key]

    state: dict = {}

    def pen(color: str | None, width: int = 1) -> None:
        style, c = (5, "#000000") if color is None else (0, color)
        obj(("pen", color, width), lambda: rec(0x02FA, struct.pack("<HhhI", style, width, 0, _colorref(c))))

    def brush(color: str | None) -> None:
        style, c = (1, "#000000") if color is None else (0, color)
        obj(("brush", color), lambda: rec(0x02FC, struct.pack("<HIH", style, _colorref(c), 0)))

    def font(size: int, bold: bool, angle: int = 0) -> None:
        face = FACE.encode("cp949")[:31]
        obj(("font", size, bold, angle), lambda: rec(0x02FB, struct.pack(
            "<hhhhhBBBBBBBB", -size, 0, angle, angle, 700 if bold else 400, 0, 0, 0, 129, 0, 0, 0, 0)
            + face + b"\x00" * (32 - len(face))))

    rec(0x0103, struct.pack("<H", 8))  # SETMAPMODE MM_ANISOTROPIC
    rec(0x020B, struct.pack("<hh", 0, 0))  # SETWINDOWORG
    rec(0x020C, struct.pack("<hh", d.height, d.width))  # SETWINDOWEXT (y, x)
    rec(0x0102, struct.pack("<H", 1))  # SETBKMODE TRANSPARENT
    align = color = None
    for op in d.ops:
        if op[0] == "rect":
            _, x, y, w, h, fill, stroke = op
            pen(stroke)
            brush(fill)
            rec(0x041B, struct.pack("<hhhh", y + h, x + w, y, x))  # RECTANGLE bottom, right, top, left
        elif op[0] == "line":
            _, x1, y1, x2, y2, c, width = op
            pen(c, width)
            rec(0x0214, struct.pack("<hh", y1, x1))
            rec(0x0213, struct.pack("<hh", y2, x2))
        elif op[0] == "poly":
            _, pts, fill, stroke, width = op
            pen(stroke, width)
            brush(fill)
            rec(0x0324, struct.pack("<h", len(pts)) + b"".join(struct.pack("<hh", x, y) for x, y in pts))  # POLYGON
        elif op[0] == "vtext":
            _, x, y, s, size, c, bold = op
            font(size, bold, 900)
            if align != "c":
                align = "c"
                rec(0x012E, struct.pack("<H", ALIGN_WMF["c"]))
            if c != color:
                color = c
                rec(0x0209, struct.pack("<I", _colorref(c)))
            raw = s.encode("cp949", "replace")
            rec(0x0A32, struct.pack("<hhhH", y, x, len(raw), 0) + raw)
        else:
            _, x, y, s, size, c, bold, al = op
            font(size, bold)
            if al != align:
                align = al
                rec(0x012E, struct.pack("<H", ALIGN_WMF[al]))  # SETTEXTALIGN (top)
            if c != color:
                color = c
                rec(0x0209, struct.pack("<I", _colorref(c)))
            raw = s.encode("cp949", "replace")
            rec(0x0A32, struct.pack("<hhhH", y, x, len(raw), 0) + raw)  # EXTTEXTOUT
    rec(0x0000)
    body = b"".join(records)
    header = struct.pack("<HHHIHIH", 1, 9, 0x0300, (18 + len(body)) // 2, len(objects), largest, 0)
    return header + body


def to_emf(d: Drawing) -> bytes:
    """An enhanced metafile (``CF_ENHMETAFILE``); text is UTF-16 (MS-EMF)."""
    records: list[bytes] = []
    handles: dict[tuple, int] = {}
    state: dict = {}

    def rec(kind: int, params: bytes = b"") -> None:
        params += b"\x00" * (-len(params) % 4)
        records.append(struct.pack("<II", kind, 8 + len(params)) + params)

    def obj(key: tuple, make) -> None:
        if key not in handles:
            handles[key] = len(handles) + 1
            make(handles[key])
        if state.get(key[0]) != handles[key]:
            rec(37, struct.pack("<I", handles[key]))
            state[key[0]] = handles[key]

    def pen(color: str | None, width: int = 1) -> None:
        style, c = (5, "#000000") if color is None else (0, color)
        obj(("pen", color, width), lambda h: rec(38, struct.pack("<IIiiI", h, style, width, 0, _colorref(c))))

    def brush(color: str | None) -> None:
        style, c = (1, "#000000") if color is None else (0, color)
        obj(("brush", color), lambda h: rec(39, struct.pack("<IIII", h, style, _colorref(c), 0)))

    def font(size: int, bold: bool, angle: int = 0) -> None:
        face = FACE.encode("utf-16-le")[:62]
        obj(("font", size, bold, angle), lambda h: rec(82, struct.pack("<IiiiiiBBBBBBBB", h, -size, 0, angle, angle, 700 if bold else 400,
                                                              0, 0, 0, 129, 0, 0, 0, 0) + face + b"\x00" * (64 - len(face))))

    rec(18, struct.pack("<I", 1))  # SETBKMODE TRANSPARENT
    align = color = None
    for op in d.ops:
        if op[0] == "rect":
            _, x, y, w, h, fill, stroke = op
            pen(stroke)
            brush(fill)
            rec(43, struct.pack("<iiii", x, y, x + w, y + h))
        elif op[0] == "line":
            _, x1, y1, x2, y2, c, width = op
            pen(c, width)
            rec(27, struct.pack("<ii", x1, y1))
            rec(54, struct.pack("<ii", x2, y2))
        elif op[0] == "poly":
            _, pts, fill, stroke, width = op
            pen(stroke, width)
            brush(fill)
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            rec(86, struct.pack("<iiiiI", min(xs), min(ys), max(xs), max(ys), len(pts))
                + b"".join(struct.pack("<hh", x, y) for x, y in pts))  # POLYGON16
        else:
            if op[0] == "vtext":
                _, x, y, s, size, c, bold = op
                al, angle = "c", 900
            else:
                _, x, y, s, size, c, bold, al = op
                angle = 0
            font(size, bold, angle)
            if al != align:
                align = al
                rec(22, struct.pack("<I", ALIGN_WMF[al]))
            if c != color:
                color = c
                rec(24, struct.pack("<I", _colorref(c)))
            raw = s.encode("utf-16-le")
            n = len(raw) // 2
            off_string = 8 + 68
            off_dx = off_string + len(raw) + (-len(raw) % 4)
            dx = [text_width(ch, size, bold) for ch in s]
            dx += [0] * (n - len(dx))  # a character beyond the BMP takes two code units
            body = struct.pack("<iiiiIff", 0, 0, -1, -1, 1, 1.0, 1.0)  # bounds, GM_COMPATIBLE, scales
            body += struct.pack("<iiIIIiiiiI", x, y, n, off_string, 0, 0, 0, -1, -1, off_dx)
            body += raw + b"\x00" * (-len(raw) % 4) + struct.pack(f"<{n}i", *dx[:n])
            rec(84, body)
    rec(14, struct.pack("<III", 0, 16, 20))  # EOF
    body = b"".join(records)
    total = 108 + len(body)
    dev_w, dev_h, mm_w, mm_h = 1920, 1080, 508, 286  # a 96 dpi device
    header = struct.pack("<II4i4i4sIIIHHIII2i2i", 1, 108, 0, 0, d.width - 1, d.height - 1, 0, 0,
                         d.width * 2540 // 96, d.height * 2540 // 96, b" EMF", 0x10000, total, len(records) + 1,
                         len(handles) + 1, 0, 0, 0, 0, dev_w, dev_h, mm_w, mm_h)
    header += struct.pack("<IIIii", 0, 0, 0, mm_w * 1000, mm_h * 1000)
    return header + body


def to_dib(d: Drawing) -> bytes:
    """A 24-bit DIB (``CF_DIB``) of the rectangles and lines; there is no font rasterizer, so text shows as grey bars."""
    w, h = d.width, d.height
    pixels = [bytearray(b"\xff" * (3 * w)) for _ in range(h)]

    def box(x, y, bw, bh, color):
        bgr = bytes((int(color[5:7], 16), int(color[3:5], 16), int(color[1:3], 16)))
        x1, x2 = max(x, 0), min(x + bw, w)
        for row in range(max(y, 0), min(y + bh, h)):
            if x2 > x1:
                pixels[row][3 * x1:3 * x2] = bgr * (x2 - x1)

    for op in d.ops:
        if op[0] == "rect":
            _, x, y, bw, bh, fill, stroke = op
            if fill:
                box(x, y, bw, bh, fill)
            if stroke:
                for a in ((x, y, bw, 1), (x, y + bh - 1, bw, 1), (x, y, 1, bh), (x + bw - 1, y, 1, bh)):
                    box(*a, stroke)
        elif op[0] == "line":
            _, x1, y1, x2, y2, c, width = op
            n = max(abs(x2 - x1), abs(y2 - y1), 1)
            for i in range(n + 1):
                box(x1 + (x2 - x1) * i // n, y1 + (y2 - y1) * i // n, width, width, c)
        elif op[0] == "poly":
            _, pts, fill, stroke, _width = op
            if fill:
                for row in range(max(min(q[1] for q in pts), 0), min(max(q[1] for q in pts), h)):
                    cuts = sorted(a[0] + (row + 0.5 - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                                  for a, b in zip(pts, pts[1:] + pts[:1]) if (a[1] <= row + 0.5) != (b[1] <= row + 0.5))
                    for left, right in zip(cuts[::2], cuts[1::2]):
                        box(int(left), row, int(right - left) + 1, 1, fill)
        elif op[0] == "vtext":
            _, x, y, s, size, _c, bold = op
            tw = text_width(s, size, bold)
            box(x + size // 4, y - tw // 2, size // 2, tw, "#999999")
        else:
            _, x, y, s, size, _c, bold, al = op
            tw = text_width(s, size, bold)
            box(x - (tw if al == "r" else tw // 2 if al == "c" else 0), y + size // 3, tw, size // 2, "#999999")
    stride = (3 * w + 3) & ~3
    body = b"".join(bytes(row) + b"\x00" * (stride - 3 * w) for row in reversed(pixels))
    return struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(body), 3780, 3780, 0, 0) + body
