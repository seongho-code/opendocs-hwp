"""OLE objects embedded in HWP / HWPX documents: what is inside, and a picture to show for it.

An embedded OLE object (HWP 5.0 ``BinData/BINnnnn.OLE``, HWPX ``BinData/oleN.ole``) is the 4-byte little-endian
size of a compound file followed by that compound file [관찰: basic_ole.hwp, reader_writer_SimpleOLE.hwpx; the HWPX
file has the same bytes as the HWP stream]. The compound file holds the streams every embedded OLE object has:

* ``\\x01CompObj``: class name (user type) and ProgID, e.g. ``PBrush`` (MS-OLEDS 2.3.7),
* ``\\x01Ole``: object flags,
* ``\\x02OlePres000``: the cached presentation: clipboard format, aspect, size and the picture data
  (a Windows metafile for ``CF_METAFILEPICT``, an enhanced metafile for ``CF_ENHMETAFILE``, a DIB for ``CF_DIB``)
  (MS-OLEDS 2.3.4 "OLEPresentationStream"; a layout that old MFC/한글 writers use),
* ``\\x01Ole10Native``: the object's own data for old-style objects; for Paint bitmaps it is a size and a BMP file.

A 한글 chart is an OLE object too: its compound file has the stream ``Contents`` (the old 한글 Neo chart) and/or
``OOXMLChartContents`` (a DrawingML ``c:chartSpace`` document) [스펙 4.3.9.6].

This module reads those pieces defensively (a damaged object gives ``None`` or a placeholder, never an exception)
and turns the presentation into something a browser can draw: BMP/PNG/JPEG bytes as they are, DIBs as BMP files,
metafiles as SVG (the common records only, see :func:`wmf_to_svg` and :func:`emf_to_svg`).
"""

from __future__ import annotations

import base64
import html
import struct
from dataclasses import dataclass

from .hwp5.cfb import CfbError, CompoundFile

CF_BITMAP, CF_METAFILEPICT, CF_DIB, CF_ENHMETAFILE = 2, 3, 8, 14
MAX_PREVIEW = 64 * 1024 * 1024
MAX_RECORDS = 200000

CHART_STREAM = "OOXMLChartContents"
LEGACY_CHART_STREAM = "Contents"


def strip_size(data: bytes) -> bytes:
    """The compound file inside an OLE item: skips the 4-byte size when it matches (a bare compound file passes)."""
    if len(data) >= 12 and data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return data
    if len(data) >= 12 and struct.unpack_from("<I", data)[0] == len(data) - 4:
        return data[4:]
    if len(data) >= 12 and data[4:12] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return data[4:]  # size field off by some bytes: trust the signature
    raise ValueError("not an OLE compound file")


def with_size(cfb_bytes: bytes) -> bytes:
    return struct.pack("<I", len(cfb_bytes)) + cfb_bytes


def open_compound(data: bytes) -> CompoundFile | None:
    try:
        return CompoundFile.open(strip_size(data))
    except (CfbError, ValueError, struct.error, IndexError, KeyError, OverflowError):
        return None


def _lpstr(d: bytes, at: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<I", d, at)
    if n == 0 or n > 4096 or at + 4 + n > len(d):
        return "", at + 4
    raw = d[at + 4:at + 4 + n].split(b"\x00")[0]
    return raw.decode("cp949", "replace"), at + 4 + n


def comp_obj(d: bytes) -> tuple[str, str]:
    """(user type, ProgID) of a ``\\x01CompObj`` stream; empty strings when it does not parse (MS-OLEDS 2.3.7)."""
    try:
        at = 28  # CompObjHeader
        user, at = _lpstr(d, at)
        (marker,) = struct.unpack_from("<I", d, at)
        at += 4 if marker in (0, 0xFFFFFFFF) else 4 + marker if marker < 4096 else 4
        if marker == 0xFFFFFFFF:
            at += 4  # clipboard format id
        prog, _ = _lpstr(d, at)
        return user, prog
    except (struct.error, IndexError):
        return "", ""


@dataclass
class OleInfo:
    streams: list[str]
    user_type: str = ""
    prog_id: str = ""
    kind: str = "ole"  # "ole" | "chart" | "legacy-chart"
    chart_xml: bytes | None = None
    legacy_chart: bytes | None = None

    @property
    def class_name(self) -> str:
        return self.user_type or self.prog_id or ""


def describe(data: bytes) -> OleInfo | None:
    """What an embedded OLE item is; ``None`` when it is no compound file."""
    cf = open_compound(data)
    if cf is None:
        return None
    try:
        streams = cf.streams()
    except (CfbError, KeyError):
        return None
    info = OleInfo(streams)
    names = {s: s for s in streams}
    if "\x01CompObj" in names:
        try:
            info.user_type, info.prog_id = comp_obj(cf.read("\x01CompObj"))
        except (KeyError, CfbError):
            pass
    if CHART_STREAM in names:
        try:
            info.chart_xml = cf.read(CHART_STREAM)
            info.kind = "chart"
        except (KeyError, CfbError):
            pass
    if LEGACY_CHART_STREAM in names and info.kind != "chart":
        try:
            raw = cf.read(LEGACY_CHART_STREAM)
            if b"VtChart" in raw[:200]:
                info.legacy_chart = raw
                info.kind = "legacy-chart"
        except (KeyError, CfbError):
            pass
    return info


# ---------------------------------------------------------------------------
# Preview picture
# ---------------------------------------------------------------------------


def _image_mime(d: bytes) -> str | None:
    if d[:2] == b"BM" and len(d) > 26:
        return "image/bmp"
    if d[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if d[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if d[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def dib_to_bmp(dib: bytes) -> bytes | None:
    """A device-independent bitmap (BITMAPINFOHEADER and pixels) as a BMP file."""
    try:
        (hsize,) = struct.unpack_from("<I", dib)
        if hsize == 12:
            w, h, planes, bpp = struct.unpack_from("<HHHH", dib, 4)
            colors = (1 << bpp) if bpp <= 8 else 0
            palette = colors * 3
        else:
            w, h, planes, bpp, comp, size, _x, _y, used, _imp = struct.unpack_from("<iiHHIIiiII", dib, 4)
            colors = used or ((1 << bpp) if bpp <= 8 else 0)
            palette = colors * 4 + (12 if comp == 3 and hsize == 40 else 0)
        if hsize < 12 or hsize > 1000 or abs(w) > 30000 or abs(h) > 30000:
            return None
        off = 14 + hsize + palette
        return b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, off) + dib
    except struct.error:
        return None


def ole_presentation(cf: CompoundFile) -> tuple[int, bytes] | None:
    """(clipboard format, data) of the first ``\\x02OlePresNNN`` stream (MS-OLEDS 2.3.4)."""
    for name in cf.streams():
        if not name.startswith("\x02OlePres"):
            continue
        try:
            d = cf.read(name)
            (marker,) = struct.unpack_from("<I", d, 0)
            at = 4
            if marker == 0xFFFFFFFF:
                (fmt,) = struct.unpack_from("<I", d, at)
                at += 4
            elif marker == 0:
                fmt = 0
            else:
                fmt = 0
                at += marker  # a clipboard format name (length-prefixed ANSI)
            (dev,) = struct.unpack_from("<I", d, at)
            at += dev if dev >= 4 else 4  # TargetDeviceSize includes its own 4 bytes
            at += 4 * 4  # aspect, lindex, advf, reserved; width, height and the data size follow
            _w, _h, size = struct.unpack_from("<III", d, at)
            at += 12
            if size == 0 or at + size > len(d):
                size = len(d) - at
            return fmt, d[at:at + size]
        except (struct.error, KeyError, CfbError):
            continue
    return None


def ole10_image(cf: CompoundFile) -> bytes | None:
    """The picture stored in ``\\x01Ole10Native`` (a 4-byte size and the file) when it is one."""
    if "\x01Ole10Native" not in cf:
        return None
    try:
        d = cf.read("\x01Ole10Native")
    except (KeyError, CfbError):
        return None
    for start in (4, 0):
        if _image_mime(d[start:]):
            return d[start:]
    return None


def preview(data: bytes) -> tuple[bytes, str] | None:
    """A picture of the object as ``(bytes, mime type)``: an image file as stored, or an SVG; ``None`` if none."""
    cf = open_compound(data)
    if cf is None:
        return None
    try:
        img = ole10_image(cf)
        if img and len(img) <= MAX_PREVIEW:
            return img, _image_mime(img) or "application/octet-stream"
        pres = ole_presentation(cf)
        if pres is None:
            return None
        fmt, body = pres
        if fmt == CF_DIB:
            bmp = dib_to_bmp(body)
            return (bmp, "image/bmp") if bmp else None
        if _image_mime(body):
            return body, _image_mime(body) or ""
        if fmt == CF_ENHMETAFILE or body[40:44] == b" EMF":
            svg = emf_to_svg(body)
        elif fmt == CF_METAFILEPICT or body[:4] in (b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00", b"\x02\x00\x09\x00"):
            svg = wmf_to_svg(body)
        else:
            return None
        return (svg.encode("utf-8"), "image/svg+xml") if svg else None
    except (CfbError, KeyError, struct.error, IndexError, ValueError, OverflowError, RecursionError):
        return None


#: CLSID of the old chart class (VtChart): with it 한글 does not draw the picture of a storage [관찰: 한글 뷰어]
_VTCHART_CLSID = bytes.fromhex("8015725a") + bytes(12)
CHART_SIZE = (32250, 18750)  # HWPUNIT of a new chart


def chart_storage(xml: bytes, base: bytes | None = None, size: tuple[int, int] | None = None) -> bytes:
    """The OLE item (size header and compound file) of a chart whose part is ``xml``.

    With ``base`` (the storage 한글 saved) its other streams stay and only ``OOXMLChartContents`` is replaced; the old
    ``Contents`` stream is dropped then, because it would no longer match [추정: 한글 prefers the OOXML stream]. The
    result is ``base`` itself when the chart did not change. Without ``base`` the compound file starts empty.

    A changed or new chart gets a picture of itself (``\\x02OlePres000``), which is what 한글 shows in an HWP 5.0 file
    [관찰]; an older picture is dropped. ``size`` is the size the chart is shown at (HWPUNIT)."""
    cf = open_compound(base) if base is not None else None
    if cf is not None:
        if CHART_STREAM in cf and cf.read(CHART_STREAM) == xml:
            return base
    else:
        cf = CompoundFile()
    cf.write(CHART_STREAM, xml)
    legacy = LEGACY_CHART_STREAM in cf
    if legacy:
        cf.delete(LEGACY_CHART_STREAM)
    for name in [n for n in cf.root.children if n.startswith("\x02OlePres")]:
        cf.delete(name)
    if legacy or cf.root.clsid[:4] == _VTCHART_CLSID[:4]:
        cf.root.clsid = bytes(16)
    picture = _chart_presentation(xml, size or CHART_SIZE)
    if picture is not None:
        cf.write("\x02OlePres000", picture)
    return with_size(cf.to_bytes())


def _chart_presentation(xml: bytes, size: tuple[int, int]) -> bytes | None:
    from . import chart_picture, ole_embed  # (they import this module)
    from .chart import parse_chart

    try:
        drawing = chart_picture.drawing(parse_chart(xml), *size)
        extent = tuple(max(1, v) * 2540 // 7200 for v in size)
        return ole_embed.presentation_stream(drawing, "wmf", extent)
    except Exception:  # noqa: BLE001 - a chart without a picture is still a chart
        return None


def placeholder_svg(label: str, width: int = 400, height: int = 300) -> str:
    """A framed box with the class name of an object whose picture we cannot draw."""
    text = html.escape(label or "OLE 개체")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" preserveAspectRatio="none">'
            f'<rect x="2" y="2" width="{width - 4}" height="{height - 4}" fill="#fafafa" stroke="#9a9a9a" '
            f'stroke-width="3" stroke-dasharray="12 8"/>'
            f'<text x="{width / 2}" y="{height / 2 - 6}" text-anchor="middle" font-family="sans-serif" '
            f'font-size="22" fill="#666">OLE 개체</text>'
            f'<text x="{width / 2}" y="{height / 2 + 24}" text-anchor="middle" font-family="sans-serif" '
            f'font-size="18" fill="#888">{text if label else ""}</text></svg>')


def view(data: bytes) -> tuple[bytes, str]:
    """What the editor shows for an OLE item: its preview or a placeholder with the class name."""
    pv = preview(data)
    if pv is not None:
        return pv
    info = describe(data)
    return placeholder_svg(info.class_name if info else "").encode("utf-8"), "image/svg+xml"


# ---------------------------------------------------------------------------
# Metafiles -> SVG
# ---------------------------------------------------------------------------


def _rgb(c: int) -> str:
    return f"#{c & 0xFF:02x}{c >> 8 & 0xFF:02x}{c >> 16 & 0xFF:02x}"


class _Gdi:
    """Drawing state shared by the WMF and EMF readers: objects table, pen/brush, window mapping."""

    def __init__(self) -> None:
        self.out: list[str] = []
        self.objects: dict[int, tuple] = {}
        self.pen = ("#000000", 1.0, False)  # colour, width, none
        self.brush = ("#ffffff", False)  # colour, none
        self.font = 16.0
        self.face = ""
        self.bold = False
        self.align = 0  # SETTEXTALIGN: 2 right, 6 centre, else left
        self.text_color = "#000000"
        self.win_org = (0.0, 0.0)
        self.win_ext = (0.0, 0.0)
        self.pos = (0.0, 0.0)
        self.limit = 0

    def style(self, fill: bool = True) -> str:
        pc, pw, pn = self.pen
        bc, bn = self.brush
        stroke = "none" if pn else pc
        f = bc if fill and not bn else "none"
        return f'fill="{f}" stroke="{stroke}" stroke-width="{max(pw, 0.0):g}"'

    def slot(self, value: tuple) -> None:
        """Store a created GDI object in the lowest free table slot (as the metafile player does)."""
        k = 0
        while k in self.objects:
            k += 1
        self.objects[k] = value

    def add(self, s: str) -> None:
        self.limit += 1
        if self.limit > MAX_RECORDS:
            raise ValueError("metafile too large")
        self.out.append(s)

    def rect(self, x1, y1, x2, y2, rx=0.0, ry=0.0) -> None:
        x, y = min(x1, x2), min(y1, y2)
        r = f' rx="{rx:g}" ry="{ry:g}"' if rx or ry else ""
        self.add(f'<rect x="{x:g}" y="{y:g}" width="{abs(x2 - x1):g}" height="{abs(y2 - y1):g}"{r} {self.style()}/>')

    def ellipse(self, x1, y1, x2, y2) -> None:
        self.add(f'<ellipse cx="{(x1 + x2) / 2:g}" cy="{(y1 + y2) / 2:g}" rx="{abs(x2 - x1) / 2:g}" '
                 f'ry="{abs(y2 - y1) / 2:g}" {self.style()}/>')

    def poly(self, pts: list[tuple[float, float]], closed: bool) -> None:
        if len(pts) < 2:
            return
        p = " ".join(f"{x:g},{y:g}" for x, y in pts)
        self.add(f'<{"polygon" if closed else "polyline"} points="{p}" {self.style(closed)}/>')

    def line_to(self, x, y) -> None:
        self.add(f'<line x1="{self.pos[0]:g}" y1="{self.pos[1]:g}" x2="{x:g}" y2="{y:g}" {self.style(False)}/>')
        self.pos = (x, y)

    def set_font(self, value: tuple) -> None:
        self.font, self.face, self.bold = value

    def text(self, x, y, s: str) -> None:
        if s.strip():
            face = "".join(c for c in self.face if c.isalnum() or c in " -_")
            family = f"'{face}', sans-serif" if face else "sans-serif"
            anchor = "middle" if self.align & 6 == 6 else "end" if self.align & 2 else ""
            extra = (f' text-anchor="{anchor}"' if anchor else "") + (' font-weight="bold"' if self.bold else "")
            self.add(f'<text x="{x:g}" y="{y + self.font:g}" font-size="{self.font:g}" font-family="{family}" '
                     f'fill="{self.text_color}"{extra} xml:space="preserve">{html.escape(s)}</text>')

    def image(self, x, y, w, h, dib: bytes) -> None:
        bmp = dib_to_bmp(dib)
        if bmp and w and h:
            uri = "data:image/bmp;base64," + base64.b64encode(bmp).decode()
            sx = "-1" if w < 0 else "1"
            self.add(f'<image x="{min(x, x + w):g}" y="{min(y, y + h):g}" width="{abs(w):g}" height="{abs(h):g}" '
                     f'preserveAspectRatio="none" href="{uri}"/>')

    def svg(self, box: tuple[float, float, float, float]) -> str:
        x, y, w, h = box
        if w <= 0 or h <= 0:
            return ""
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x:g} {y:g} {w:g} {h:g}" '
                f'preserveAspectRatio="none">' + "".join(self.out) + "</svg>")


def wmf_to_svg(d: bytes) -> str:
    """A Windows metafile (optionally with the placeable header) as SVG: shapes, lines, bitmaps and text.

    Records that are not handled (clipping, regions, palettes, raster operations beyond copy) are skipped.
    """
    at = 0
    placeable = None
    if d[:4] == b"\xd7\xcd\xc6\x9a":
        left, top, right, bottom = struct.unpack_from("<4h", d, 6)
        placeable = (left, top, right - left, bottom - top)
        at = 22
    _type, hsize = struct.unpack_from("<HH", d, at)[:2]
    at += hsize * 2
    g = _Gdi()
    sel = 0
    have_ext = False

    def pt(p: int) -> tuple[int, int]:
        return struct.unpack_from("<hh", d, p)  # (x, y) as stored: y comes first for most records, see callers

    n = 0
    while at + 6 <= len(d):
        size, fn = struct.unpack_from("<IH", d, at)
        if size < 3 or at + size * 2 > len(d):
            break
        p = at + 6
        end = at + size * 2
        n += 1
        if n > MAX_RECORDS:
            break
        if fn == 0x0000:
            break
        if fn == 0x020B:  # SETWINDOWORG (y, x)
            y, x = struct.unpack_from("<hh", d, p)
            g.win_org = (x, y)
        elif fn == 0x020C:  # SETWINDOWEXT (y, x)
            y, x = struct.unpack_from("<hh", d, p)
            g.win_ext = (x, y)
            have_ext = True
        elif fn == 0x02FC:  # CREATEBRUSHINDIRECT: style, colour, hatch
            style, color = struct.unpack_from("<HI", d, p)
            g.slot(("brush", (_rgb(color), style == 1)))
        elif fn == 0x02FA:  # CREATEPENINDIRECT: style, width (x, y), colour
            style, wx, _wy, color = struct.unpack_from("<HhhI", d, p)
            g.slot(("pen", (_rgb(color), float(max(wx, 1)), style == 5)))
        elif fn == 0x02FB:  # CREATEFONTINDIRECT: height first
            (height,) = struct.unpack_from("<h", d, p)
            weight = struct.unpack_from("<h", d, p + 8)[0] if p + 10 <= end else 0
            face = d[p + 18:min(p + 50, end)].split(b"\x00")[0].decode("cp949", "replace")
            g.slot(("font", (float(abs(height) or 16), face, weight >= 600)))
        elif fn in (0x00F7, 0x01F9, 0x0142):  # palette / pattern brush / DIB pattern brush: a slot, nothing to draw
            g.slot(("other", None))
        elif fn == 0x012D:  # SELECTOBJECT
            (sel,) = struct.unpack_from("<H", d, p)
            kind, val = g.objects.get(sel, ("", None))
            if kind == "brush":
                g.brush = val
            elif kind == "pen":
                g.pen = val
            elif kind == "font":
                g.set_font(val)
        elif fn == 0x012E:  # SETTEXTALIGN
            (g.align,) = struct.unpack_from("<H", d, p)
        elif fn == 0x01F0:  # DELETEOBJECT frees its slot; the next create reuses the lowest free one
            (k,) = struct.unpack_from("<H", d, p)
            g.objects.pop(k, None)
        elif fn == 0x0209:  # SETTEXTCOLOR
            (c,) = struct.unpack_from("<I", d, p)
            g.text_color = _rgb(c)
        elif fn == 0x041B:  # RECTANGLE: bottom, right, top, left
            b, r, t, l = struct.unpack_from("<4h", d, p)
            g.rect(l, t, r, b)
        elif fn == 0x061C:  # ROUNDRECT: ellipse height, width, bottom, right, top, left
            eh, ew, b, r, t, l = struct.unpack_from("<6h", d, p)
            g.rect(l, t, r, b, ew / 2, eh / 2)
        elif fn == 0x0418:  # ELLIPSE
            b, r, t, l = struct.unpack_from("<4h", d, p)
            g.ellipse(l, t, r, b)
        elif fn in (0x0324, 0x0325):  # POLYGON / POLYLINE
            (cnt,) = struct.unpack_from("<h", d, p)
            pts = [struct.unpack_from("<hh", d, p + 2 + 4 * k) for k in range(max(0, min(cnt, (end - p - 2) // 4)))]
            g.poly([(float(x), float(y)) for x, y in pts], fn == 0x0324)
        elif fn == 0x0214:  # MOVETO (y, x)
            y, x = struct.unpack_from("<hh", d, p)
            g.pos = (x, y)
        elif fn == 0x0213:  # LINETO (y, x)
            y, x = struct.unpack_from("<hh", d, p)
            g.line_to(x, y)
        elif fn == 0x0521:  # TEXTOUT: count, string, y, x
            (cnt,) = struct.unpack_from("<h", d, p)
            s = d[p + 2:p + 2 + max(cnt, 0)].decode("cp949", "replace")
            q = p + 2 + ((cnt + 1) & ~1)
            y, x = struct.unpack_from("<hh", d, q)
            g.text(x, y, s)
        elif fn == 0x0A32:  # EXTTEXTOUT: y, x, count, options, [rect], string
            y, x, cnt, opt = struct.unpack_from("<hhhH", d, p)
            q = p + 8 + (8 if opt & 6 else 0)
            g.text(x, y, d[q:q + max(cnt, 0)].decode("cp949", "replace"))
        elif fn == 0x0F43:  # STRETCHDIB: rop, usage, srcH, srcW, srcY, srcX, destH, destW, destY, destX, DIB
            rop, _use, _sh, _sw, _sy, _sx, dh, dw, dy, dx = struct.unpack_from("<IHhhhhhhhh", d, p)
            g.image(dx, dy, dw, dh, d[p + 22:end])
        elif fn == 0x0B41:  # DIBSTRETCHBLT: rop, srcH, srcW, srcY, srcX, destH, destW, destY, destX, DIB
            rop, _sh, _sw, _sy, _sx, dh, dw, dy, dx = struct.unpack_from("<Ihhhhhhhh", d, p)
            g.image(dx, dy, dw, dh, d[p + 20:end])
        at = end
    if placeable is not None and not have_ext:
        box = placeable
    elif have_ext:
        box = (g.win_org[0], g.win_org[1], g.win_ext[0], g.win_ext[1])
    else:
        box = placeable or (0, 0, 0, 0)
    if box[2] < 0 or box[3] < 0:
        box = (box[0] + min(box[2], 0), box[1] + min(box[3], 0), abs(box[2]), abs(box[3]))
    return g.svg(box)


def emf_to_svg(d: bytes) -> str:
    """An enhanced metafile as SVG (shapes, lines, polygons, bitmaps and text); other records are skipped."""
    rtype, rsize = struct.unpack_from("<II", d, 0)
    if rtype != 1 or d[40:44] != b" EMF":
        raise ValueError("not an EMF")
    bl, bt, br, bb = struct.unpack_from("<4i", d, 8)  # bounds in device units
    fl, ft, fr, fb = struct.unpack_from("<4i", d, 24)  # frame in 0.01 mm
    g = _Gdi()
    at = 0
    n = 0
    table: dict[int, tuple] = {}
    org = (0.0, 0.0)
    ext = None
    while at + 8 <= len(d):
        t, size = struct.unpack_from("<II", d, at)
        if size < 8 or at + size > len(d):
            break
        p = at + 8
        end = at + size
        n += 1
        if n > MAX_RECORDS or t == 14:
            break
        if t == 10:  # SETWINDOWORGEX
            org = tuple(float(v) for v in struct.unpack_from("<ii", d, p))
        elif t == 9:  # SETWINDOWEXTEX
            ext = tuple(float(v) for v in struct.unpack_from("<ii", d, p))
        elif t == 39:  # CREATEBRUSHINDIRECT: ihBrush, style, colour, hatch
            ih, style, color, _h = struct.unpack_from("<IIII", d, p)
            table[ih] = ("brush", (_rgb(color), style == 1))
        elif t == 38:  # CREATEPEN: ihPen, style, width (x, y), colour
            ih, style, wx, _wy, color = struct.unpack_from("<IIiiI", d, p)
            table[ih] = ("pen", (_rgb(color), float(max(wx, 1)), style == 5))
        elif t == 95:  # EXTCREATEPEN: ihPen, offBmi, cbBmi, offBits, cbBits, style, width, brush style, colour
            ih, _a, _b, _c, _dd, style, wx, _bs, color = struct.unpack_from("<IIIIIIIII", d, p)
            table[ih] = ("pen", (_rgb(color), float(max(wx, 1)), (style & 0xFF) == 5))
        elif t == 82:  # EXTCREATEFONTINDIRECTW: ihFont, LOGFONT (height first)
            ih, height = struct.unpack_from("<Ii", d, p)
            weight = struct.unpack_from("<i", d, p + 20)[0] if p + 24 <= end else 0
            face = d[p + 32:min(p + 96, end)].decode("utf-16-le", "replace").split("\x00")[0]
            table[ih] = ("font", (float(abs(height) or 16), face, weight >= 600))
        elif t == 37:  # SELECTOBJECT
            (ih,) = struct.unpack_from("<I", d, p)
            if ih & 0x80000000:  # stock objects: white/black brush, null brush, black/null pen
                stock = ih & 0x7FFFFFFF
                if stock == 0:
                    g.brush = ("#ffffff", False)
                elif stock == 4:
                    g.brush = ("#000000", False)
                elif stock == 5:
                    g.brush = ("#000000", True)
                elif stock == 7:
                    g.pen = ("#000000", 1.0, False)
                elif stock == 8:
                    g.pen = ("#000000", 1.0, True)
            else:
                kind, val = table.get(ih, ("", None))
                if kind == "brush":
                    g.brush = val
                elif kind == "pen":
                    g.pen = val
                elif kind == "font":
                    g.set_font(val)
        elif t == 22:  # SETTEXTALIGN
            (g.align,) = struct.unpack_from("<I", d, p)
        elif t == 40:  # DELETEOBJECT
            (ih,) = struct.unpack_from("<I", d, p)
            table.pop(ih, None)
        elif t == 24:  # SETTEXTCOLOR
            (c,) = struct.unpack_from("<I", d, p)
            g.text_color = _rgb(c)
        elif t == 43:  # RECTANGLE: left, top, right, bottom
            g.rect(*struct.unpack_from("<4i", d, p))
        elif t == 44:  # ROUNDRECT: box, corner width, height
            l, tp, r, b, cw, ch = struct.unpack_from("<6i", d, p)
            g.rect(l, tp, r, b, cw / 2, ch / 2)
        elif t == 42:  # ELLIPSE
            g.ellipse(*struct.unpack_from("<4i", d, p))
        elif t == 27:  # MOVETOEX
            g.pos = tuple(float(v) for v in struct.unpack_from("<ii", d, p))
        elif t == 54:  # LINETO
            x, y = struct.unpack_from("<ii", d, p)
            g.line_to(x, y)
        elif t in (86, 87):  # POLYGON16 / POLYLINE16: bounds(16), count, points
            (cnt,) = struct.unpack_from("<I", d, p + 16)
            cnt = min(cnt, (end - p - 20) // 4)
            g.poly([(float(x), float(y)) for x, y in (struct.unpack_from("<hh", d, p + 20 + 4 * k) for k in range(cnt))],
                   t == 86)
        elif t in (3, 4):  # POLYGON / POLYLINE (32-bit points)
            (cnt,) = struct.unpack_from("<I", d, p + 16)
            cnt = min(cnt, (end - p - 20) // 8)
            g.poly([(float(x), float(y)) for x, y in (struct.unpack_from("<ii", d, p + 20 + 8 * k) for k in range(cnt))],
                   t == 3)
        elif t == 84:  # EXTTEXTOUTW: bounds(16), mode, xscale, yscale, reference (x, y), chars, offString, options...
            x, y, chars, off = struct.unpack_from("<iiII", d, p + 28)
            raw = d[at + off:at + off + 2 * min(chars, 4096)]
            g.text(x, y, raw.decode("utf-16-le", "replace"))
        elif t == 81:  # STRETCHDIBITS: bounds(16), xDest, yDest, xSrc, ySrc, cxSrc, cySrc, offBmi, cbBmi, offBits, cbBits,
            # usage, rop, cxDest, cyDest
            xd, yd, _xs, _ys, _cxs, _cys, off_bmi, cb_bmi, off_bits, cb_bits, _use, rop, cxd, cyd = \
                struct.unpack_from("<iiiiiiIIIIIIii", d, p + 16)
            if cb_bmi and off_bmi + cb_bmi <= size:
                g.image(xd, yd, cxd, cyd, d[at + off_bmi:at + off_bmi + cb_bmi] + d[at + off_bits:at + off_bits + cb_bits])
        at = end
    if ext is not None and ext[0] and ext[1]:
        box = (org[0], org[1], ext[0], ext[1])
    else:
        box = (float(bl), float(bt), float(br - bl + 1), float(bb - bt + 1))
        if box[2] <= 1 or box[3] <= 1:
            box = (0.0, 0.0, float(fr - fl), float(fb - ft))
    return g.svg(box)
